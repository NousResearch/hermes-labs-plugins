"""REST /models unreachable: the picker lists the signed-in Copilot CLI's catalog, not STATIC_MODELS."""

from unittest.mock import patch

from github_copilot_plugin.copilot import catalog
from github_copilot_plugin.copilot.activation import copilot_user_flow
from github_copilot_plugin.copilot_acp import catalog as acp_catalog


def test_rest_failure_falls_back_to_cli_catalog():
    with copilot_user_flow(), patch.object(catalog, "_fetch_github_models", return_value=None), \
            patch.object(acp_catalog, "session_models", return_value=["auto", "new-model-a", "new-model-b"]) as cli:
        assert catalog.copilot_picker_catalog(force_refresh=True) == ["new-model-a", "new-model-b"]
    cli.assert_called_once_with(True)


def test_rest_success_never_spawns_cli():
    with copilot_user_flow(), patch.object(catalog, "_fetch_github_models", return_value=["rest-model"]), \
            patch.object(acp_catalog, "session_models") as cli:
        assert catalog.copilot_picker_catalog() == ["rest-model"]
    cli.assert_not_called()


def test_cli_unavailable_keeps_none_contract():
    with copilot_user_flow(), patch.object(catalog, "_fetch_github_models", return_value=None), \
            patch.object(acp_catalog, "session_models", return_value=None):
        assert catalog.copilot_picker_catalog() is None


def test_home_that_never_chose_copilot_does_not_spawn_cli():
    with patch("github_copilot_plugin.copilot.activation.github_calls_allowed", return_value=False), \
            patch.object(acp_catalog, "session_models") as cli:
        assert catalog.copilot_picker_catalog() is None
    cli.assert_not_called()
