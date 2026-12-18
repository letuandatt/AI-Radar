"""Integration tests for Application Lifecycle with ComponentRegistry."""

from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr

from app.config.settings import Settings
from app.core.application import (
    get_component,
    shutdown_application,
    start_application,
)
from app.core.lifecycle import ApplicationLifecycle, ApplicationState


@pytest.fixture(autouse=True)
def isolate_external_components(monkeypatch):
    """Exercise the real registry without opening service clients or reading secrets."""
    from app.core import application

    for name in (
        "repository",
        "retrieval",
        "app_service",
        "llm_chain",
        "analysis",
        "processing",
        "acquisition",
        "trend",
        "importance",
        "intelligence",
        "digest",
    ):
        monkeypatch.setattr(application, f"_init_{name}", MagicMock())
        monkeypatch.setattr(application, f"_shutdown_{name}", MagicMock())
    settings = Settings.model_construct(groq_api_key=SecretStr("test-key"))
    monkeypatch.setattr(application, "get_settings", lambda: settings)
    monkeypatch.setattr(application, "_registry", None)
    yield
    if application._registry is not None:
        application._registry.shutdown_all()


@patch("app.core.application._shutdown_storage")
@patch("app.core.application._init_storage")
@patch("app.core.application._shutdown_scheduler")
@patch("app.core.application._init_scheduler")
@patch("app.core.application._shutdown_logging")
@patch("app.core.application._init_logging")
def test_application_initializes_components_via_registry(
    mock_init_logging,
    mock_shutdown_logging,
    mock_init_scheduler,
    mock_shutdown_scheduler,
    mock_init_storage,
    mock_shutdown_storage,
):
    """Verify that application uses ComponentRegistry to initialize components."""
    mock_init_logging.return_value = "logging"
    mock_init_scheduler.return_value = MagicMock()
    mock_init_storage.return_value = MagicMock()

    lifecycle = ApplicationLifecycle()

    # Act
    start_application(lifecycle)

    # Assert: All init functions were called by the registry
    mock_init_logging.assert_called_once()
    mock_init_scheduler.assert_called_once()
    mock_init_storage.assert_called_once()

    assert lifecycle.state is ApplicationState.RUNNING


@patch("app.core.application._shutdown_storage")
@patch("app.core.application._init_storage")
@patch("app.core.application._shutdown_scheduler")
@patch("app.core.application._init_scheduler")
@patch("app.core.application._shutdown_logging")
@patch("app.core.application._init_logging")
def test_application_shuts_down_components_via_registry(
    mock_init_logging,
    mock_shutdown_logging,
    mock_init_scheduler,
    mock_shutdown_scheduler,
    mock_init_storage,
    mock_shutdown_storage,
):
    """Verify that application shuts down components via registry."""
    mock_init_logging.return_value = "logging"
    mock_init_scheduler.return_value = MagicMock()
    mock_init_storage.return_value = MagicMock()

    lifecycle = ApplicationLifecycle()

    # Setup
    start_application(lifecycle)

    # Act
    shutdown_application(lifecycle)

    # Assert: All shutdown functions were called by the registry
    mock_shutdown_logging.assert_called_once()
    mock_shutdown_scheduler.assert_called_once()
    mock_shutdown_storage.assert_called_once()

    assert lifecycle.state is ApplicationState.STOPPED


@patch("app.core.application._shutdown_storage")
@patch("app.core.application._init_storage")
@patch("app.core.application._shutdown_scheduler")
@patch("app.core.application._init_scheduler")
@patch("app.core.application._shutdown_logging")
@patch("app.core.application._init_logging")
def test_get_component_retrieves_initialized_component(
    mock_init_logging,
    mock_shutdown_logging,
    mock_init_scheduler,
    mock_shutdown_scheduler,
    mock_init_storage,
    mock_shutdown_storage,
):
    """Verify that get_component returns the correct instance."""
    mock_scheduler = MagicMock()
    mock_init_scheduler.return_value = mock_scheduler
    mock_init_logging.return_value = "logging"
    mock_init_storage.return_value = MagicMock()

    lifecycle = ApplicationLifecycle()
    start_application(lifecycle)

    # Assert: Components can be retrieved by name
    assert get_component("scheduler") is mock_scheduler
    assert get_component("logging") == "logging"


@patch("app.core.application._shutdown_storage")
@patch("app.core.application._init_storage")
@patch("app.core.application._shutdown_scheduler")
@patch("app.core.application._init_scheduler")
@patch("app.core.application._shutdown_logging")
@patch("app.core.application._init_logging")
def test_application_components_initialized_in_priority_order(
    mock_init_logging,
    mock_shutdown_logging,
    mock_init_scheduler,
    mock_shutdown_scheduler,
    mock_init_storage,
    mock_shutdown_storage,
):
    """Verify that components are initialized in ascending priority order."""
    call_order = []
    mock_init_logging.side_effect = lambda: call_order.append("logging") or "logging"
    mock_init_scheduler.side_effect = lambda: call_order.append("scheduler") or MagicMock()
    mock_init_storage.side_effect = lambda: call_order.append("storage") or MagicMock()

    lifecycle = ApplicationLifecycle()
    start_application(lifecycle)

    assert call_order == ["logging", "scheduler", "storage"]


@patch("app.core.application._shutdown_storage")
@patch("app.core.application._init_storage")
@patch("app.core.application._shutdown_scheduler")
@patch("app.core.application._init_scheduler")
@patch("app.core.application._shutdown_logging")
@patch("app.core.application._init_logging")
def test_application_components_shutdown_in_reverse_priority_order(
    mock_init_logging,
    mock_shutdown_logging,
    mock_init_scheduler,
    mock_shutdown_scheduler,
    mock_init_storage,
    mock_shutdown_storage,
):
    """Verify that components are shut down in descending priority order."""
    mock_init_logging.return_value = "logging"
    mock_init_scheduler.return_value = MagicMock()
    mock_init_storage.return_value = MagicMock()

    shutdown_order = []
    mock_shutdown_logging.side_effect = lambda x: shutdown_order.append("logging")
    mock_shutdown_scheduler.side_effect = lambda x: shutdown_order.append("scheduler")
    mock_shutdown_storage.side_effect = lambda x: shutdown_order.append("storage")

    lifecycle = ApplicationLifecycle()
    start_application(lifecycle)
    shutdown_application(lifecycle)

    assert shutdown_order == ["storage", "scheduler", "logging"]


@patch("app.core.application._shutdown_storage")
@patch("app.core.application._init_storage")
@patch("app.core.application._shutdown_scheduler")
@patch("app.core.application._init_scheduler")
@patch("app.core.application._shutdown_logging")
@patch("app.core.application._init_logging")
def test_application_rollback_when_storage_fails(
    mock_init_logging,
    mock_shutdown_logging,
    mock_init_scheduler,
    mock_shutdown_scheduler,
    mock_init_storage,
    mock_shutdown_storage,
):
    """Verify that initialized components are rolled back if a later component fails."""
    mock_init_logging.return_value = "logging"
    mock_init_scheduler.return_value = MagicMock()
    mock_init_storage.side_effect = RuntimeError("Storage connection failed")

    lifecycle = ApplicationLifecycle()

    with pytest.raises(RuntimeError, match="Storage connection failed"):
        start_application(lifecycle)

    # Logging and Scheduler were initialized, so they must be shut down (rolled back)
    mock_shutdown_logging.assert_called_once()
    mock_shutdown_scheduler.assert_called_once()
    # Storage failed to init, so its shutdown should NOT be called by the registry rollback
    mock_shutdown_storage.assert_not_called()

    assert lifecycle.state is ApplicationState.STOPPED


@patch("app.core.application._shutdown_storage")
@patch("app.core.application._init_storage")
@patch("app.core.application._shutdown_scheduler")
@patch("app.core.application._init_scheduler")
@patch("app.core.application._shutdown_logging")
@patch("app.core.application._init_logging")
def test_get_component_returns_real_instances(
    mock_init_logging,
    mock_shutdown_logging,
    mock_init_scheduler,
    mock_shutdown_scheduler,
    mock_init_storage,
    mock_shutdown_storage,
):
    """Verify that get_component returns the actual instances created during startup."""
    mock_scheduler = MagicMock()
    mock_init_logging.return_value = "logging"
    mock_init_scheduler.return_value = mock_scheduler
    mock_init_storage.return_value = MagicMock()

    lifecycle = ApplicationLifecycle()
    start_application(lifecycle)

    # Assert: Components can be retrieved and are the exact instances created
    assert get_component("scheduler") is mock_scheduler
    assert get_component("logging") == "logging"

    # Cleanup
    shutdown_application(lifecycle)


def test_registry_wires_shared_qa_and_chat_before_web(monkeypatch, tmp_path):
    from app.api.config import WebConfig
    from app.core import application
    from app.services.qa import ChatService, QAService

    for name in ("logging", "scheduler", "storage"):
        monkeypatch.setattr(application, f"_init_{name}", MagicMock())
        monkeypatch.setattr(application, f"_shutdown_{name}", MagicMock())
    application._init_repository.return_value.config.sqlite_path = tmp_path / "knowledge.db"
    lifecycle = ApplicationLifecycle()
    with (
        patch("app.api.config.WebConfig", return_value=WebConfig(_env_file=None, enabled=True)),
        patch("app.services.repository.bootstrap.create_manual_llm_chain") as manual,
        patch("app.api.bootstrap.WebServer") as server,
    ):
        start_application(lifecycle)
        entries = application._registry._entries
        assert [entries[name].priority for name in ("digest", "qa", "chat", "web")] == [
            45,
            46,
            47,
            70,
        ]
        bound = server.call_args.args[0].state.services
        qa, chat = get_component("qa"), get_component("chat")
        assert isinstance(qa, QAService) and bound.qa is qa
        assert isinstance(chat, ChatService) and bound.chat is chat
        assert chat._qa is qa
        chain = get_component("llm_chain")
        assert qa._executor._analyzer._provider is chain
        assert qa._executor._answer_model._provider is chain
        assert qa._executor._searcher._retrieval is get_component("retrieval")
        assert bound.llm._chain is chain
        assert bound.llm_status is not None
        assert bound.llm_usage is not None
        assert bound.manual_add._extractor._llm_provider is manual.return_value
        chain.structured_chat.assert_not_called()
        manual.return_value.structured_chat.assert_not_called()
        assert not (tmp_path / "knowledge.db").exists()
        shutdown_application(lifecycle)
