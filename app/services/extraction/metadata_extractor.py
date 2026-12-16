"""Metadata Extraction Service using LLM.

This service extracts structured metadata (topics, entities, summary,
relevance_score) from NormalizedArticle objects using LLM.

Architecture:
- Uses the LLMProvider protocol via LLMProviderChain (ARCH-002 multi-provider):
  retry, circuit breaker, fallback, rate limiting and cost tracking are
  provided by the chain — extraction must NOT call a raw LangChain model.
- Async processing with semaphore-based concurrency control; sync provider
  calls are bridged through asyncio.to_thread (same pattern as ContentAnalyzer).
- Structured output via Pydantic schema (AI-001 + AI-004)
- Content sanitization before LLM call (SEC-001)
- Prompt template with <untrusted_data> boundary (ARCH-001)
"""

import asyncio
import time
from html import escape
from pathlib import Path
from typing import cast

from langchain_core.prompts import PromptTemplate

from app.core.logger import get_logger
from app.integrations.llm.provider import LLMProvider
from app.models.enriched_article import EnrichedArticle
from app.models.metadata import ExtractionResult
from app.models.normalized_article import NormalizedArticle
from app.services.article_evidence import clean_article_statement
from app.services.extraction.content_sanitizer import ContentSanitizer

logger = get_logger(__name__)

# Path to prompt template (ARCH-001)
_PROMPT_FILE = Path("prompts/extraction/metadata.md")


class ContentTooShortError(Exception):
    """Raised when article content is below the minimum length threshold.

    These articles are skipped BEFORE calling the LLM to save compute resources
    and avoid empty/invalid extraction results.
    """


class MetadataExtractor:
    """Extracts structured metadata from articles using LLM.

    All LLM calls go through the injected LLMProvider (LLMProviderChain in
    production): one shared chain means one budget, one rate limiter and one
    fallback policy across analysis and extraction.

    Thread Safety:
        Uses asyncio.Semaphore for concurrency control.
        All methods are async-safe.
    """

    def __init__(
        self,
        llm_provider: LLMProvider,
        sanitizer: ContentSanitizer,
        max_concurrent: int = 2,
        min_content_length: int = 50,
    ) -> None:
        """Initialize the MetadataExtractor.

        Args:
            llm_provider: LLM provider (e.g. LLMProviderChain) providing
                structured_chat with retry/budget/rate-limit protection.
            sanitizer: ContentSanitizer instance for SEC-001 pre-processing.
            max_concurrent: Maximum concurrent LLM calls (semaphore limit).
            min_content_length: Articles with content shorter than this are
                skipped without calling the LLM.
        """
        self._llm_provider = llm_provider
        self._sanitizer = sanitizer
        self._max_concurrent = max_concurrent
        self._min_content_length = min_content_length

        # Load prompt template from file (ARCH-001)
        self._prompt = self._load_prompt_template()

        # Semaphore for concurrency control
        self._semaphore = asyncio.Semaphore(max_concurrent)

        logger.info(
            "MetadataExtractor initialized: max_concurrent=%d, min_content_length=%d",
            max_concurrent,
            min_content_length,
        )

    def _load_prompt_template(self) -> PromptTemplate:
        """Load prompt template from file (ARCH-001).

        Returns:
            PromptTemplate with {content_text} input variable.

        Raises:
            FileNotFoundError: If prompt file doesn't exist.
        """
        if not _PROMPT_FILE.exists():
            raise FileNotFoundError(f"Prompt template not found: {_PROMPT_FILE.absolute()}")

        prompt_text = _PROMPT_FILE.read_text(encoding="utf-8")

        return PromptTemplate(
            template=prompt_text,
            input_variables=["content_text"],
        )

    async def extract_batch(self, articles: list[NormalizedArticle]) -> list[EnrichedArticle]:
        """Extract metadata for a batch of articles (async).

        Uses asyncio.Semaphore to limit concurrent LLM calls and
        asyncio.gather for parallel execution.

        Args:
            articles: List of NormalizedArticles to process.

        Returns:
            List of EnrichedArticle with extraction results.
        """
        if not articles:
            logger.debug("MetadataExtractor received empty batch")
            return []

        total = len(articles)
        logger.info("=" * 80)
        logger.info("METADATA EXTRACTION BATCH START")
        logger.info("Total articles: %d", total)
        logger.info("=" * 80)

        batch_start_time = time.time()

        # Create tasks with semaphore-limited concurrency
        tasks = [
            self._extract_with_semaphore(article, idx, total)
            for idx, article in enumerate(articles)
        ]

        # Run all tasks concurrently, capture exceptions per-task
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Build EnrichedArticle list from results
        enriched_articles: list[EnrichedArticle] = []
        success_count = 0
        failed_count = 0
        skipped_count = 0

        for article, result in zip(articles, results):
            # Handle skipped articles (content too short)
            if isinstance(result, ContentTooShortError):
                skipped_count += 1
                enriched_articles.append(
                    EnrichedArticle(
                        article=article,
                        extraction=None,
                        extraction_status="skipped",
                        extraction_error=str(result),
                    )
                )
            elif isinstance(result, Exception):
                # Extraction failed with exception
                failed_count += 1
                logger.error(
                    "FAILED: [%s] %s - %s",
                    article.article_id[:16],
                    article.title[:60],
                    str(result),
                )
                enriched_articles.append(
                    EnrichedArticle(
                        article=article,
                        extraction=None,
                        extraction_status="failed",
                        extraction_error=str(result),
                    )
                )
            elif isinstance(result, ExtractionResult):
                # Extraction succeeded
                success_count += 1
                enriched_articles.append(
                    EnrichedArticle(
                        article=article,
                        extraction=result,
                        extraction_status="success",
                    )
                )
            else:
                # Unexpected result type
                failed_count += 1
                logger.error(
                    "UNEXPECTED: [%s] %s - Unexpected result type: %s",
                    article.article_id[:16],
                    article.title[:60],
                    type(result).__name__,
                )
                enriched_articles.append(
                    EnrichedArticle(
                        article=article,
                        extraction=None,
                        extraction_status="failed",
                        extraction_error=f"Unexpected result type: {type(result).__name__}",
                    )
                )

        batch_elapsed = time.time() - batch_start_time

        # Summary
        logger.info("=" * 80)
        logger.info("METADATA EXTRACTION BATCH COMPLETED")
        logger.info("Total time: %.2fs", batch_elapsed)
        logger.info("Results:")
        logger.info("  ✓ Success: %d (%.1f%%)", success_count, success_count / total * 100)
        logger.info("  ⊘ Skipped: %d (%.1f%%)", skipped_count, skipped_count / total * 100)
        logger.info("  ✗ Failed:  %d (%.1f%%)", failed_count, failed_count / total * 100)
        logger.info("=" * 80)

        return enriched_articles

    async def _extract_with_semaphore(
        self, article: NormalizedArticle, current_idx: int, total: int
    ) -> ExtractionResult:
        """Extract metadata with semaphore-limited concurrency.

        Args:
            article: The article to extract metadata from.
            current_idx: Current article index (for progress tracking).
            total: Total number of articles in batch.

        Returns:
            ExtractionResult with extracted metadata.
        """
        async with self._semaphore:
            return await self.extract_single(article, current_idx, total)

    async def extract_single(
        self, article: NormalizedArticle, current_idx: int, total: int
    ) -> ExtractionResult:
        """Extract metadata from a single article.

        Pipeline:
        1. Pre-filter: skip if content too short
        2. Sanitize content (SEC-001)
        3. Build prompt with <untrusted_data> boundary
        4. Call LLM provider structured_chat (asyncio.to_thread bridge)
        5. Return parsed ExtractionResult

        Args:
            article: The NormalizedArticle to extract metadata from.
            current_idx: Current article index (for progress tracking).
            total: Total number of articles in batch.

        Returns:
            ExtractionResult with extracted metadata.

        Raises:
            ContentTooShortError: If content is below min_content_length.
            Exception: If LLM call fails.
        """
        start_time = time.time()
        article_id_prefix = article.article_id[:16]
        progress_prefix = f"[{current_idx + 1}/{total}]"

        # Step 1: Pre-filter content quá ngắn TRƯỚC khi gọi LLM
        content_length = len(article.content.strip())
        if content_length < self._min_content_length:
            logger.info(
                "%s [%s] SKIPPED (content too short: %d chars)",
                progress_prefix,
                article_id_prefix,
                content_length,
            )
            raise ContentTooShortError(
                f"content length {content_length} < min {self._min_content_length}"
            )

        # Step 2: Sanitize content (SEC-001 pre-processing)
        source = f"Title: {article.title}\nBody: {article.content}"
        sanitized_content = escape(self._sanitizer.sanitize(source), quote=False)

        # Step 3+4: Build prompt, call provider in a worker thread
        prompt_text = self._prompt.format(content_text=sanitized_content)
        result = cast(
            ExtractionResult,
            await asyncio.to_thread(
                self._llm_provider.structured_chat, prompt_text, ExtractionResult
            ),
        )

        elapsed = time.time() - start_time

        # Log success with timing
        logger.info(
            "%s [%s] ✓ %d topics, %d entities, score=%.2f (%.1fs) | %s",
            progress_prefix,
            article_id_prefix,
            len(result.topics),
            len(result.entities),
            result.relevance_score,
            elapsed,
            article.title[:50],
        )

        summary = clean_article_statement(result.summary, sanitized_content)
        return result.model_copy(update={"summary": summary})
