"""Synchronous access to a single formatted question-answering turn."""

from app.models.read_scope import ReadScope, scoped
from app.services.qa.formatter import AnswerFormatter
from app.services.qa.models import QAAnswer
from app.services.qa.rag_executor import RAGExecutor


class QAService:
    """Execute one request without retaining the question or its evidence."""

    def __init__(self, executor: RAGExecutor, formatter: AnswerFormatter) -> None:
        self._executor = executor
        self._formatter = formatter

    def ask(
        self,
        question: str,
        *,
        context_knowledge_id: str | None = None,
        scope: ReadScope | None = None,
    ) -> QAAnswer:
        result = self._executor.execute(
            question, context_knowledge_id=context_knowledge_id, **scoped(scope)
        )
        return self._formatter.format(result)
