"""QA service delegates a single turn, including its optional knowledge pin."""

from unittest.mock import Mock

import pytest

from app.services.qa import AnswerFormatter, QAService, QAUnavailableError, RAGExecutor


@pytest.mark.parametrize("pin", [None, "article-9"])
def test_ask_passes_pin_and_formats_exactly_one_result(pin):
    executor = Mock(spec=RAGExecutor)
    formatter = Mock(spec=AnswerFormatter)
    service = QAService(executor, formatter)
    assert service.ask("What changed?", context_knowledge_id=pin) is formatter.format.return_value
    executor.execute.assert_called_once_with("What changed?", context_knowledge_id=pin)
    formatter.format.assert_called_once_with(executor.execute.return_value)


def test_failed_execution_cannot_be_formatted_as_a_refusal():
    executor = Mock(spec=RAGExecutor)
    formatter = Mock(spec=AnswerFormatter)
    failure = QAUnavailableError("unavailable")
    executor.execute.side_effect = failure
    with pytest.raises(QAUnavailableError) as caught:
        QAService(executor, formatter).ask("What changed?")
    assert caught.value is failure
    formatter.format.assert_not_called()
