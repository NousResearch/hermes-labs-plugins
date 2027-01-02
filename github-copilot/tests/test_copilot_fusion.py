"""Copilot Fusion is a CLI routing choice, not an HTTP model or a reasoning effort."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import providers
from hermes_cli.models import CuratedFallbackModels, provider_model_ids

providers.get_provider_profile("copilot-acp")
from github_copilot_plugin.copilot_acp import catalog  # noqa: E402


TIERS = {"fusion": "standard", "fusion-high": "high", "fusion-max": "max"}


def test_curated_fusion_choices_are_acp_only(monkeypatch):
    monkeypatch.setattr(catalog, "session_models", lambda force_refresh: None)
    monkeypatch.setattr(
        "github_copilot_plugin.copilot.activation.github_calls_allowed", lambda: False
    )
    models = provider_model_ids("copilot-acp", force_refresh=True)
    assert isinstance(models, CuratedFallbackModels)
    assert "copilot-acp" in models
    assert [m for m in models if m.startswith("fusion")] == list(TIERS)
    assert not set(TIERS).intersection(
        provider_model_ids("copilot", force_refresh=True)
    )


def test_session_router_offers_fusion_without_mutating_cli_model_ids(monkeypatch):
    live = ["auto", "gpt-4.1"]
    monkeypatch.setattr(catalog, "session_models", lambda force_refresh: live)
    assert provider_model_ids("copilot-acp", force_refresh=True) == [*live, *TIERS]
    assert live == ["auto", "gpt-4.1"]
    live.remove("auto")  # e.g. the CLI filtered out a policy-disabled router
    assert provider_model_ids("copilot-acp", force_refresh=True) == ["gpt-4.1"]


def test_http_fallback_adds_tiers_only_for_acp(monkeypatch):
    monkeypatch.setattr(catalog, "session_models", lambda force_refresh: None)
    http_ids = ["gpt-4.1"]
    http = providers.get_provider_profile("copilot")
    monkeypatch.setattr(http, "picker_catalog", lambda refresh: http_ids)
    assert catalog.acp_picker_catalog() == ["gpt-4.1", *TIERS]
    assert http_ids == ["gpt-4.1"]


@pytest.mark.parametrize(
    ("live", "choice"),
    [
        (None, "fusion-high"),
        (["auto", "gpt-4.1"], "fusion-high"),
        (["org/custom"], "org/custom"),
    ],
)
def test_setup_offers_tiers_only_with_router_or_fallback(monkeypatch, live, choice):
    from hermes_cli.config import load_config
    from github_copilot_plugin.copilot import catalog as http_catalog
    from github_copilot_plugin.copilot_acp import setup

    def pick(models, **kwargs):
        assert kwargs["confirm_provider"] == "copilot-acp"
        if live is None or "auto" in live:
            assert [m for m in models if m.startswith("fusion")] == list(TIERS)
            assert kwargs["notes"]["fusion"] == "Copilot Fusion Standard"
            assert "gpt-4.1" in models
        else:
            assert models == live
        if live:
            assert models[: len(live)] == live
        return choice

    monkeypatch.setattr(setup, "_cli_status", lambda: ({"command": "copilot"}, None))
    monkeypatch.setattr(catalog, "session_models", lambda force_refresh: live)
    monkeypatch.setattr(
        http_catalog, "fetch_github_model_catalog", lambda *a, **kw: None
    )
    monkeypatch.setattr("hermes_cli.auth_model_picker.prompt_model_selection", pick)
    profile = providers.get_provider_profile("copilot-acp")
    profile.model_setup_flow({})
    saved = load_config()["model"]
    assert saved["provider"] == "copilot-acp"
    assert saved["default"] == choice
    assert saved["base_url"] == "acp://copilot"


def test_fusion_replaces_generic_effort_prompt_only_for_tier_choices():
    efforts = providers.get_provider_profile("copilot-acp").setup_reasoning_efforts
    assert all(efforts(mid) == () for mid in TIERS)
    assert efforts("gpt-5") is None


@pytest.mark.parametrize(("model", "tier"), TIERS.items())
def test_fusion_launches_with_tier_without_overriding_next_model(tmp_path, model, tier):
    # The CLI exposes `auto`, not `fusion`, in session/new. Report both the
    # process flags and any subsequent ACP model switch back over stdio.
    server = tmp_path / "copilot.py"
    server.write_text(
        """import json, sys
selected = None
for line in sys.stdin:
    req = json.loads(line)
    method = req["method"]
    result = {}
    if method == "initialize":
        result = {"protocolVersion": 1}
    elif method == "session/new":
        result = {"sessionId": "s", "configOptions": [{
            "id": "model", "category": "model", "currentValue": "auto",
            "options": [{"value": "auto"}, {"value": "gpt-4.1"}]}]}
    elif method in ("session/set_config_option", "session/set_model"):
        selected = req["params"].get("value", req["params"].get("modelId"))
    elif method == "session/prompt":
        text = json.dumps([sys.argv[1:], selected])
        print(json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": {
            "update": {"sessionUpdate": "agent_message_chunk", "content": {"text": text}}
        }}), flush=True)
        result = {"stopReason": "end_turn"}
    print(json.dumps({"jsonrpc": "2.0", "id": req["id"], "result": result}), flush=True)
""",
        encoding="utf-8",
    )
    client = providers.get_provider_profile("copilot-acp").create_client(
        command=sys.executable,
        args=[str(server), "--no-auto-update"],
        acp_cwd=str(tmp_path),
    )

    def turn(mid):
        response = client.chat.completions.create(
            model=mid,
            messages=[{"role": "user", "content": "hi"}],
            reasoning_effort="medium",
        )
        return json.loads(response.choices[0].message.content)

    assert turn(model) == [
        ["--no-auto-update", "--model", "fusion", "--fusion-tier", tier],
        None,
    ]
    assert turn("gpt-4.1") == [["--no-auto-update"], "gpt-4.1"]
    assert client.is_closed


def test_overlapping_tiers_are_isolated_even_if_spawn_fails(monkeypatch):
    client = providers.get_provider_profile("copilot-acp").create_client(
        args=["--acp", "--stdio"]
    )
    rendezvous = Barrier(2, timeout=10)

    def spawn():
        rendezvous.wait()
        args = list(client._acp_args)
        rendezvous.wait()
        raise RuntimeError(args)

    def run(model):
        with pytest.raises(RuntimeError) as exc:
            client._run_prompt("hi", timeout_seconds=10, model=model)
        assert client._acp_args == ["--acp", "--stdio"]
        return exc.value.args[0]

    monkeypatch.setattr(client, "_spawn", spawn)
    with ThreadPoolExecutor(max_workers=2) as pool:
        high, auto = pool.map(run, ["fusion-high", "auto"])
    assert high == ["--acp", "--stdio", "--model", "fusion", "--fusion-tier", "high"]
    assert auto == ["--acp", "--stdio"]


@pytest.mark.parametrize("flags", [["--model", "gpt-4.1"], ["--fusion-tier=max"]])
def test_conflicting_routing_flags_fail_before_launch(monkeypatch, flags):
    client = providers.get_provider_profile("copilot-acp").create_client(
        args=["--acp", *flags]
    )
    monkeypatch.setattr(
        client, "_spawn", lambda: pytest.fail("conflicting flags reached CLI")
    )
    with pytest.raises(ValueError, match="HERMES_COPILOT_ACP_ARGS"):
        client._run_prompt("hi", timeout_seconds=10, model="fusion")
