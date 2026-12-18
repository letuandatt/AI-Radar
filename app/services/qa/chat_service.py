"""Stateless chat responses and transport-independent delivery events."""

import re
from collections.abc import Iterator
from uuid import uuid4

from app.config.qa import QAConfig
from app.core.logger import get_logger
from app.models.read_scope import ReadScope, public_link, scoped
from app.services.qa.models import (
    ChatCitation,
    ChatResponse,
    ChatStreamEvent,
    QAAnswer,
    QANotFoundError,
    QARequestError,
)
from app.services.qa.service import QAService
from app.services.repository.access_service import RepositoryAccessService

logger = get_logger(__name__)
_CONVERSATION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _answer_chunks(answer: str) -> Iterator[str]:
    """Keep whitespace, including Markdown indentation and line breaks."""
    for match in re.finditer(r"\S+\s*|\s+", answer):
        yield match[0]


class ChatService:
    """Share one validated and formatted response across JSON and streaming transports."""

    def __init__(
        self, qa_service: QAService, access: RepositoryAccessService, config: QAConfig
    ) -> None:
        self._qa = qa_service
        self._access = access
        self._config = config

    def validate_context(
        self, context_knowledge_id: str | None, *, scope: ReadScope | None = None
    ) -> None:
        """Check a pin before committing stream headers."""
        if context_knowledge_id is not None:
            detail = self._access.get_knowledge_item(context_knowledge_id)
            if detail is None or (
                scope is not None and not scope.allows(detail.source_type, detail.source_name)
            ):
                raise QANotFoundError("Knowledge item not found")

    def validate_request(self, query: str, conversation_id: str | None) -> None:
        if not query.strip():
            raise QARequestError("Query is empty")
        if len(query.strip()) > self._config.max_question_chars:
            raise QARequestError("Query is too long")
        if conversation_id is not None and not _CONVERSATION_ID.fullmatch(conversation_id):
            raise QARequestError("Invalid conversation ID")

    def _conversation_id(self, query: str, conversation_id: str | None) -> str:
        self.validate_request(query, conversation_id)
        return conversation_id if conversation_id is not None else uuid4().hex

    @staticmethod
    def _to_response(cid: str, answer: QAAnswer) -> ChatResponse:
        grounded = answer.status == "answered" and bool(answer.citations)
        return ChatResponse(
            conversation_id=cid,
            answer=answer.answer,
            citations=[
                ChatCitation(
                    knowledge_id=source.knowledge_id,
                    title=source.title,
                    url=source.source_url,
                    relevance_score=source.relevance_score,
                    label=source.label,
                )
                for source in answer.citations
            ]
            if grounded
            else [],
            grounded=grounded,
            confidence=answer.confidence,
        )

    def ask(
        self,
        query: str,
        *,
        conversation_id: str | None = None,
        context_knowledge_id: str | None = None,
        scope: ReadScope | None = None,
    ) -> ChatResponse:
        cid = self._conversation_id(query, conversation_id)
        # Even query analysis costs a model call. An empty collection has no evidence.
        if not self._access.has_live_items():
            if context_knowledge_id is not None:
                raise QANotFoundError("Knowledge item not found")
            return ChatResponse(conversation_id=cid, answer="", grounded=False, confidence=0.0)
        if scope is not None:
            self.validate_context(context_knowledge_id, scope=scope)
        answer = self._qa.ask(query, context_knowledge_id=context_knowledge_id, **scoped(scope))
        if scope is not None:
            for source in answer.citations:
                live = self._access.get_knowledge_item(source.knowledge_id)
                if (
                    live is None
                    or not scope.allows(live.source_type, live.source_name)
                    or live.title != source.title
                    or public_link(live.source_url or "") != source.source_url
                ):
                    raise QANotFoundError("Citation unavailable")
        return self._to_response(cid, answer)

    def stream(
        self,
        query: str,
        *,
        conversation_id: str | None = None,
        context_knowledge_id: str | None = None,
        scope: ReadScope | None = None,
    ) -> Iterator[ChatStreamEvent]:
        """Signal retrieval immediately, then split the validated Markdown, never raw LLM output."""
        cid = self._conversation_id(query, conversation_id)
        yield ChatStreamEvent("meta", {"conversation_id": cid, "phase": "retrieving"})
        try:
            response = self.ask(
                query,
                conversation_id=cid,
                context_knowledge_id=context_knowledge_id,
                **scoped(scope),
            )
            for chunk in _answer_chunks(response.answer):
                yield ChatStreamEvent("token", {"text": chunk})
            yield ChatStreamEvent("done", response.model_dump(mode="json"))
        except QANotFoundError:
            yield ChatStreamEvent(
                "error", {"code": "not_found", "message": "Knowledge item not found"}
            )
        except QARequestError:
            yield ChatStreamEvent(
                "error", {"code": "invalid_request", "message": "Invalid request"}
            )
        except Exception as error:
            # HTTP status is already committed. Never send or log exception text.
            logger.warning("Chat stream failed (%s)", type(error).__name__)
            yield ChatStreamEvent("error", {"code": "unavailable", "message": "Answer unavailable"})
