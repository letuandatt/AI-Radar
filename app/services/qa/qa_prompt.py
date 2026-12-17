"""Build one grounded answer prompt from the validated QA context."""

import html

from app.config.qa import QAConfig
from app.core.logger import get_logger
from app.prompts.builder import PromptBuilder, PromptBuildError
from app.prompts.loader import PromptLoader
from app.services.qa.models import ContextBlock, ContextPack, QARequestError, QueryAnalysis

logger = get_logger(__name__)


def _format_block(block: ContextBlock) -> str:
    """Keep raw text here so the builder escapes all evidence exactly once."""
    published = block.published_at.isoformat() if block.published_at is not None else "unknown"
    return (
        f"[{block.label}] {block.title}\n"
        f"source_type: {block.source_type} | source_name: {block.source_name}\n"
        f"url: {block.source_url}\n"
        f"published_at: {published}\n"
        f"content:\n{block.text}"
    )


class QAPromptFactory:
    """Load the answer template once and isolate the data for each request."""

    def __init__(self, prompt_loader: PromptLoader, config: QAConfig) -> None:
        self._template = prompt_loader.load("qa/semantic_answer")

    def build(self, analysis: QueryAnalysis, pack: ContextPack) -> str:
        """Build a prompt without exposing internal record identifiers."""
        if pack.is_empty():
            raise QARequestError("No context to build prompt")
        if (
            self._template.count("{question}") != 1
            or self._template.count("{untrusted_data}") != 1
            or "{content_text}" in self._template
        ):
            raise PromptBuildError("QA template requires exactly one question and evidence slot")

        context_text = "\n\n".join(_format_block(block) for block in pack.blocks)
        question = f"<user_question>\n{html.escape(analysis.question)}\n</user_question>"
        prompt = (
            PromptBuilder.from_string(self._template)
            .with_variable("question", question)
            .with_untrusted_data(context_text)
            .build()
        )
        logger.debug("QA prompt built: estimated_tokens=%d", len(prompt) // 4)
        return prompt
