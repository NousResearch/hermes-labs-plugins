"""DingTalk cases that lived in Hermes core's shared test files until DingTalk left core, ported to the
plugin package (standalone send, allowlists, env-only credentials, the nested allowlist bridge, and the
multiplexed secondary-profile scope)."""

import asyncio
import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agent import secret_scope as ss
from gateway.config import Platform, PlatformConfig


def _send(extra, chat_id, message, home=None):
    from dingtalk_plugin.adapter import _standalone_send
    pconfig = SimpleNamespace(token=None, extra=extra or {}, home_channel=SimpleNamespace(chat_id=home))
    return asyncio.run(_standalone_send(pconfig, chat_id, message))


def _send_home(extra, message):
    """To a home channel that is a known group: the one chat the static robot webhook may stand in for."""
    from dingtalk_plugin.robot_api import KnownChats
    KnownChats().remember("cidHome==", is_group=True, staff_id="")
    return _send(extra, "cidHome==", message, home="cidHome==")


def _httpx_resp(json_data=None):
    resp = MagicMock()
    resp.status_code = 200
    resp.json = MagicMock(return_value=json_data or {"errcode": 0, "errmsg": "ok"})
    resp.raise_for_status = MagicMock()
    return resp


def _httpx_client(resp):
    client = AsyncMock()
    client.post = AsyncMock(return_value=resp)
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=client)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx, client


class TestStandaloneSend:
    def test_success(self):
        ctx, client = _httpx_client(_httpx_resp())
        with patch("httpx.AsyncClient", return_value=ctx):
            result = _send_home({"webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=abc"}, "hello dingtalk")
        assert result.pop("warnings")
        assert result == {"success": True, "platform": "dingtalk", "chat_id": "cidHome=="}
        args = client.post.await_args
        assert args[0][0] == "https://oapi.dingtalk.com/robot/send?access_token=abc"
        assert args[1]["json"] == {"msgtype": "markdown", "markdown": {"title": "hello dingtalk", "text": "hello dingtalk"}}

    def test_http_error_redacts_access_token_in_exception_text(self):
        robot_credential = "robot-credential-123456789"
        resp = _httpx_resp()
        resp.raise_for_status = MagicMock(side_effect=Exception(
            f"POST https://oapi.dingtalk.com/robot/send?access_token={robot_credential} returned 401"))
        ctx, _ = _httpx_client(resp)
        with patch("httpx.AsyncClient", return_value=ctx):
            result = _send_home({"webhook_url": f"https://oapi.dingtalk.com/robot/send?access_token={robot_credential}"}, "hi")
        assert robot_credential not in result["error"]
        assert "access_token=***" in result["error"]

    def test_env_var_fallback(self):
        ctx, client = _httpx_client(_httpx_resp())
        with patch("httpx.AsyncClient", return_value=ctx), \
                patch.dict(os.environ, {"DINGTALK_WEBHOOK_URL": "https://oapi.dingtalk.com/robot/send?access_token=env"}):
            result = _send_home({}, "hi")
        assert result["success"] is True
        assert "access_token=env" in client.post.await_args[0][0]


GROUP, DM, UNSEEN = "cidGroupAAAAAAAAAAAAAAAA==", "cidDirectAAAAAAAAAAAAAAA==", "cidUnseenAAAAAAAAAAAAAAA=="


@pytest.fixture
def robot_api(monkeypatch):
    """DingTalk's robot API and one robot webhook behind the real httpx client: ``posts`` is what each URL received."""
    import httpx

    from dingtalk_plugin.robot_api import KnownChats

    posts = {}

    def answer(request):
        if request.url.path == "/media/upload":
            kind = request.url.params["type"]
            posts.setdefault("uploads", []).append((kind, request.content))
            return httpx.Response(200, json={"errcode": 0, "media_id": f"@{kind}"})
        body = json.loads(request.content)
        name = request.url.path.rsplit("/", 1)[-1] if request.url.host == "api.dingtalk.com" else "webhook"
        posts[name] = body
        if name == "accessToken":
            return httpx.Response(200, json={"accessToken": "token", "expireIn": 7200})
        if body.get("openConversationId") in (DM, UNSEEN):
            return httpx.Response(400, json={"code": "resource.not.found", "message": "robot does not exist"})
        return httpx.Response(200, json={"processQueryKey": "key", "errcode": 0})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    chats = KnownChats()
    chats.remember(GROUP, is_group=True, staff_id="alice")
    chats.remember(DM, is_group=False, staff_id="alice")
    return posts


@pytest.mark.parametrize("chat_id, recipient", [
    (GROUP, {"openConversationId": GROUP}), (DM, {"userIds": ["alice"]}), (UNSEEN, None)])
def test_standalone_send_reaches_the_named_chat_or_fails(robot_api, chat_id, recipient):
    """The static webhook posts to its own group whatever chat was named, so it must not be used here (#40818)."""
    extra = {"client_id": "id", "client_secret": "secret", "webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=x"}
    result = _send(extra, chat_id, "for this chat only", home=UNSEEN)
    assert "webhook" not in robot_api
    if recipient is None:
        assert "robot does not exist" in result["error"]
        return
    assert result == {"success": True, "platform": "dingtalk", "chat_id": chat_id, "message_id": "key"}
    sent = robot_api.get("send") or robot_api["batchSend"]
    assert recipient.items() <= sent.items()
    assert json.loads(sent["msgParam"])["text"] == "for this chat only"


def test_gateway_send_without_a_session_webhook_uses_the_robot_api(robot_api):
    """After a restart, or once the webhook expired, a scheduled message has no session webhook (#40818)."""
    import httpx

    from dingtalk_plugin.adapter import DingTalkAdapter

    async def run():
        adapter = DingTalkAdapter(PlatformConfig(enabled=True, extra={"client_id": "id", "client_secret": "secret"}))
        adapter._http_client, adapter._get_access_token = httpx.AsyncClient(), AsyncMock(return_value="token")
        return [await adapter.send(chat_id, "scheduled") for chat_id in (GROUP, DM, UNSEEN)]

    group, direct, unseen = asyncio.run(run())
    assert group.success and direct.success
    assert robot_api["batchSend"]["userIds"] == ["alice"]
    assert not unseen.success and "robot does not exist" in unseen.error


def _bare_adapter(extra=None):
    from dingtalk_plugin.adapter import DingTalkAdapter

    adapter = object.__new__(DingTalkAdapter)
    adapter.platform = Platform("dingtalk")
    adapter.config = PlatformConfig(enabled=True, extra=dict(extra or {}))
    return adapter


class TestAllowedChats:
    def test_empty_is_no_restriction(self):
        assert _bare_adapter()._dingtalk_allowed_chats() == set()

    def test_list_form(self):
        assert _bare_adapter({"allowed_chats": ["cidABC", "cidDEF"]})._dingtalk_allowed_chats() == {"cidABC", "cidDEF"}


BRACKET_LIST = '["-100","-200"]'


def test_bracket_list_strings_are_decoded():
    """``hermes config set KEY '["-100","-200"]'`` wrote the literal string; comma-splitting it would
    yield one bogus entry and lock out every allowlisted chat/user."""
    from dingtalk_plugin.adapter import DingTalkAdapter

    adapter = DingTalkAdapter(PlatformConfig(enabled=True, extra={"allowed_chats": BRACKET_LIST, "allowed_users": '["Alice"]'}))
    assert adapter._dingtalk_allowed_chats() == {"-100", "-200"}
    assert adapter._allowed_users == {"alice"}


def test_malformed_json_stays_on_the_comma_split_path():
    assert _bare_adapter({"allowed_chats": "[not-json"})._dingtalk_allowed_chats() == {"[not-json"}


@pytest.mark.plugin_registry
def test_env_only_credentials_count_as_connected(monkeypatch):
    """Env vars without extras: the platform is connected before any env->extra seeding has run."""
    from gateway.config import GatewayConfig

    monkeypatch.setenv("DINGTALK_CLIENT_ID", "env_cid")
    monkeypatch.setenv("DINGTALK_CLIENT_SECRET", "env_sec")
    config = GatewayConfig(platforms={Platform("dingtalk"): PlatformConfig(enabled=True, extra={})})
    assert Platform("dingtalk") in config.get_connected_platforms()


def test_nested_gateway_platforms_allowed_users_bridge_to_env(monkeypatch):
    """``gateway.platforms.dingtalk.extra.allowed_users`` (the documented config.yaml form) must reach
    DINGTALK_ALLOWED_USERS: gateway authz only consults the env var."""
    from dingtalk_plugin.adapter import _apply_yaml_config

    monkeypatch.delenv("DINGTALK_ALLOWED_USERS", raising=False)
    yaml_cfg = {"gateway": {"platforms": {"dingtalk": {"enabled": True, "extra": {"allowed_users": ["user-id-1", "user-id-2"]}}}}}
    extra = _apply_yaml_config(yaml_cfg, {})
    assert (extra or {}).get("allowed_users") == ["user-id-1", "user-id-2"]
    assert os.environ.get("DINGTALK_ALLOWED_USERS") == "user-id-1,user-id-2"


@pytest.mark.plugin_registry
def test_nested_allowed_users_reach_env_through_load_gateway_config(_isolated_hermes_home, monkeypatch):
    """Same bridge, end to end: the real config loader dispatches the plugin's ``apply_yaml_config_fn``."""
    from gateway.config import load_gateway_config

    monkeypatch.delenv("DINGTALK_ALLOWED_USERS", raising=False)
    (_isolated_hermes_home / "config.yaml").write_text(
        "gateway:\n  platforms:\n    dingtalk:\n      enabled: true\n      extra:\n"
        "        allowed_users:\n          - user-id-1\n          - user-id-2\n", encoding="utf-8")
    config = load_gateway_config()
    assert config.platforms[Platform("dingtalk")].extra["allowed_users"] == ["user-id-1", "user-id-2"]
    assert os.environ.get("DINGTALK_ALLOWED_USERS") == "user-id-1,user-id-2"


DEFAULT_ENV = {
    "DINGTALK_CLIENT_ID": "default-ding-id", "DINGTALK_CLIENT_SECRET": "default-ding-secret",
    "DINGTALK_WEBHOOK_URL": "https://oapi.dingtalk.com/robot/send?access_token=DEFAULT",
    "DINGTALK_ALLOWED_USERS": "default-admin",
}
SECONDARY = {
    "DINGTALK_CLIENT_ID": "bot2-ding-id", "DINGTALK_CLIENT_SECRET": "bot2-ding-secret",
    "DINGTALK_WEBHOOK_URL": "https://oapi.dingtalk.com/robot/send?access_token=BOT2",
}


@pytest.fixture
def secondary_scope(monkeypatch):
    """Default profile in os.environ, multiplex on, a secondary profile's secret scope installed."""
    for key, value in DEFAULT_ENV.items():
        monkeypatch.setenv(key, value)
    ss.set_multiplex_active(True)
    token = ss.set_secret_scope(SECONDARY)
    yield
    ss.reset_secret_scope(token)
    ss.set_multiplex_active(False)


def test_client_id_follows_the_scoped_secret(secondary_scope):
    from dingtalk_plugin.adapter import _credentials

    assert _credentials(None) == (SECONDARY["DINGTALK_CLIENT_ID"], SECONDARY["DINGTALK_CLIENT_SECRET"])


def test_standalone_send_posts_to_the_scoped_robot_webhook(secondary_scope):
    ctx, client = _httpx_client(_httpx_resp())
    with patch("httpx.AsyncClient", return_value=ctx):
        result = _send_home({}, "hi")
    assert result.get("success") is True
    assert client.post.await_args[0][0] == SECONDARY["DINGTALK_WEBHOOK_URL"]


def test_allowed_users_gate_ignores_the_default_profile_env(secondary_scope):
    """The default profile's DINGTALK_ALLOWED_USERS never answers a secondary scope's gate."""
    adapter = _bare_adapter()
    assert set(adapter._csv_setting("allowed_users", "DINGTALK_ALLOWED_USERS")) == set()
    token = ss.set_secret_scope({**SECONDARY, "DINGTALK_ALLOWED_USERS": "Bot2Admin"})
    try:
        assert {u.lower() for u in adapter._csv_setting("allowed_users", "DINGTALK_ALLOWED_USERS")} == {"bot2admin"}
    finally:
        ss.reset_secret_scope(token)


def test_home_group_known_before_the_update_still_gets_its_messages(robot_api, monkeypatch):
    """The plugin's own chat list is empty right after an update; Hermes' directory already knows the group."""
    from gateway import channel_directory
    monkeypatch.setattr(channel_directory, "load_directory",
                        lambda: {"platforms": {"dingtalk": [{"id": UNSEEN, "name": "Home", "type": "group"}]}})
    extra = {"client_id": "id", "client_secret": "secret", "webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=x"}
    assert _send(extra, UNSEEN, "daily report", home=UNSEEN)["warnings"]
    assert robot_api["webhook"]["markdown"]["text"] == "daily report"


def test_long_scheduled_report_arrives_whole(tmp_path):
    """Hermes shortens scheduled text to 4000 characters for an adapter that cannot split it."""
    from gateway.config import GatewayConfig
    from gateway.delivery import DeliveryRouter

    from dingtalk_plugin.adapter import DingTalkAdapter

    adapter = DingTalkAdapter(PlatformConfig(enabled=True, extra={"client_id": "id", "client_secret": "secret"}))
    adapter._http_client, adapter._get_access_token = object(), AsyncMock(return_value="token")
    report = "\n".join(f"line {n} of the report" for n in range(1500)) + "\nFINAL DECISION"
    router = DeliveryRouter(GatewayConfig(), {})
    router.output_dir = tmp_path
    with patch("dingtalk_plugin.adapter.robot_send", AsyncMock(return_value="key")) as sent:
        result = asyncio.run(adapter.send(GROUP, router._cap_oversized_output(adapter, report, "daily")))
    parts = [call.args[-1] for call in sent.await_args_list]
    assert result.success and len(parts) > 1 and max(map(len, parts)) <= adapter.MAX_MESSAGE_LENGTH
    assert all(f"line {n} of the report" in "\n".join(parts) for n in range(1500)) and "FINAL DECISION" in parts[-1]


@pytest.mark.parametrize("chat_id, recipient", [(GROUP, {"openConversationId": GROUP}), (DM, {"userIds": ["alice"]}), (UNSEEN, None)])
@pytest.mark.parametrize("name, key, param", [
    ("chart.PNG", "sampleImageMsg", {"photoURL": "@image"}),
    ("report.pdf", "sampleFile", {"mediaId": "@file", "fileName": "report.pdf", "fileType": "pdf"}),
])
def test_gateway_sends_local_files_to_exactly_that_chat(robot_api, tmp_path, chat_id, recipient, name, key, param):
    """Pictures and files were always refused (#132784). One for a chat that DingTalk refuses must reach nobody else."""
    import httpx

    from dingtalk_plugin.adapter import DingTalkAdapter

    (tmp_path / name).write_bytes(b"file bytes")

    async def run():
        adapter = DingTalkAdapter(PlatformConfig(enabled=True, extra={"client_id": "id", "client_secret": "secret"}))
        adapter._http_client, adapter._get_access_token = httpx.AsyncClient(), AsyncMock(return_value="token")
        send = adapter.send_image_file if key == "sampleImageMsg" else adapter.send_document
        return await send(chat_id, str(tmp_path / name))

    result = asyncio.run(run())
    sent = robot_api.get("send") or robot_api.get("batchSend")
    if recipient is None:
        assert not result.success and "robot does not exist" in result.error and "batchSend" not in robot_api
        return
    assert result.success and sent["msgKey"] == key and json.loads(sent["msgParam"]) == param
    assert recipient.items() <= sent.items() and b"file bytes" in robot_api["uploads"][0][1]


def test_files_dingtalk_does_not_take_are_not_uploaded(robot_api, tmp_path, monkeypatch):
    import httpx

    from dingtalk_plugin import robot_api as api

    (tmp_path / "notes.md").write_text("x")
    (tmp_path / "big.zip").write_bytes(b"12345")
    monkeypatch.setattr(api, "MEDIA_LIMIT_BYTES", 4)
    for name, reason in (("notes.md", "zip file"), ("big.zip", "at most 20 MB"), ("gone.pdf", "cannot read gone.pdf")):
        with pytest.raises(api.RobotRefused, match=reason):
            asyncio.run(api.robot_send_file(httpx.AsyncClient(), "t", "robot", GROUP, {"type": "group"}, str(tmp_path / name)))
    assert robot_api == {}


@pytest.mark.plugin_registry
def test_send_message_delivers_text_and_files(robot_api, tmp_path):
    """Through Hermes' own send path: a file DingTalk does not take is reported, and the text is not lost with it."""
    from gateway.config import Platform
    from gateway.outbound.send import _send_to_platform

    (tmp_path / "report.pdf").write_bytes(b"pdf")
    (tmp_path / "notes.md").write_text("x")
    config = PlatformConfig(enabled=True, extra={"client_id": "id", "client_secret": "secret"})

    def send(text, *names):
        robot_api.clear()
        files = [(str(tmp_path / name), False) for name in names]
        return asyncio.run(_send_to_platform(Platform("dingtalk"), config, GROUP, text, media_files=files))

    both = send("daily report", "report.pdf")
    assert both["success"] and not both.get("warnings") and robot_api["send"]["msgKey"] == "sampleFile"
    partly = send("daily report", "notes.md")
    assert partly["success"] and "notes.md not sent" in partly["warnings"][0]
    assert json.loads(robot_api["send"]["msgParam"])["text"] == "daily report"
    assert "notes.md not sent" in send("", "notes.md")["error"]
