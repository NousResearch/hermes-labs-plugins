"""Tests for native IRC TLS certificate options (ca_bundle and allow_invalid_ssl)."""

from __future__ import annotations

import asyncio
import datetime
import importlib
import ipaddress
import logging
import os
import ssl
from pathlib import Path

import pytest

from gateway.config import PlatformConfig

irc = importlib.import_module("irc_plugin.adapter")


@pytest.fixture(autouse=True)
def _reset_invalid_ssl_warning(monkeypatch):
    monkeypatch.setattr(irc, "_invalid_ssl_warned", False)


def _tls_config(**extra) -> PlatformConfig:
    return PlatformConfig(
        enabled=True,
        extra={"server": "irc.example.org", "port": 6697, "nickname": "hermes", "channel": "#test", "use_tls": True, **extra},
    )


def _self_signed_loopback_cert(tmp_path: Path) -> tuple[Path, Path]:
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(65537, 2048)
    now = datetime.datetime.now(datetime.timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = tmp_path / "ca-and-server.pem", tmp_path / "server.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return cert_path, key_path


class TestTLSOptionParsing:

    @pytest.mark.parametrize("source", ["env", "config"])
    @pytest.mark.parametrize("value, expected, warned", [
        ("1", True, False), ("true", True, False), ("TRUE", True, False), ("yes", True, False), (" ON ", True, False),
        ("0", False, False), ("false", False, False), ("no", False, False), ("off", False, False), (" FALSE ", False, False),
        ("treu", False, True), ("enabled", False, True), ("none", False, True), ("2", False, True),
    ])
    def test_allow_invalid_ssl_fail_closed(self, monkeypatch, caplog, source, value, expected, warned):
        extra = {}
        if source == "env":
            monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", value)
            extra["allow_invalid_ssl"] = True  # env outranks config.yaml, valid or not
        else:
            extra["allow_invalid_ssl"] = value
        with caplog.at_level(logging.WARNING):
            assert irc._allow_invalid_ssl(extra) is expected
        assert any("certificate verification stays on" in r.getMessage() for r in caplog.records) is warned

    @pytest.mark.parametrize("env_val, extra, expected, warned", [
        (None, {}, False, False),
        (None, {"allow_invalid_ssl": True}, True, False),
        (None, {"allow_invalid_ssl": False}, False, False),
        (None, {"allow_invalid_ssl": 1}, True, False),
        (None, {"allow_invalid_ssl": 0}, False, False),
        (None, {"allow_invalid_ssl": None}, False, False),
        (None, {"allow_invalid_ssl": "   "}, False, False),
        (None, {"allow_invalid_ssl": 2}, False, True),
        ("", {"allow_invalid_ssl": True}, True, False),
        ("   ", {"allow_invalid_ssl": True}, True, False),
    ])
    def test_allow_invalid_ssl_defaults_yaml_and_blank_env(self, monkeypatch, caplog, env_val, extra, expected, warned):
        if env_val is not None:
            monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", env_val)
        with caplog.at_level(logging.WARNING):
            assert irc.IRCAdapter(_tls_config(**extra)).allow_invalid_ssl is expected
        assert any("certificate verification stays on" in r.getMessage() for r in caplog.records) is warned

    @pytest.mark.parametrize("env_val, extra_val, expected", [
        (None, None, ""),
        (None, "   ", ""),
        (" ~/env-ca.pem ", "~/yaml-ca.pem", os.path.expanduser("~/env-ca.pem")),
        ("", " ~/yaml-ca.pem ", os.path.expanduser("~/yaml-ca.pem")),
        ("   ", "~/yaml-ca.pem", os.path.expanduser("~/yaml-ca.pem")),
    ])
    def test_ca_bundle_resolution(self, monkeypatch, env_val, extra_val, expected):
        if env_val is not None:
            monkeypatch.setenv("IRC_CA_BUNDLE", env_val)
        extra = {} if extra_val is None else {"ca_bundle": extra_val}
        assert irc.IRCAdapter(_tls_config(**extra)).ca_bundle == expected


class TestSSLContextAndLoopback:

    def test_ssl_ctx_modes_and_once_per_process_warning(self, caplog):
        with caplog.at_level(logging.WARNING):
            assert irc._ssl_ctx(False, ca_bundle="/nonexistent/ca.pem", allow_invalid_ssl=True) is None
            default = irc._ssl_ctx(True)
            assert isinstance(default, ssl.SSLContext)
            assert (default.check_hostname, default.verify_mode) == (True, ssl.CERT_REQUIRED)
            assert caplog.records == []

            for _ in range(2):
                insecure = irc._ssl_ctx(True, ca_bundle="/nonexistent/ca.pem", allow_invalid_ssl=True)
                assert (insecure.check_hostname, insecure.verify_mode) == (False, ssl.CERT_NONE)
        assert sum(irc._INVALID_SSL_WARNING in r.getMessage() for r in caplog.records) == 1

    @pytest.mark.asyncio
    async def test_missing_ca_bundle_fails_cleanly(self, monkeypatch, tmp_path):
        monkeypatch.setattr("gateway.status.acquire_scoped_lock", lambda *a, **k: (True, None))
        cfg = _tls_config(ca_bundle=str(tmp_path / "does-not-exist.pem"))
        adapter = irc.IRCAdapter(cfg)
        assert await adapter.connect() is False and adapter.fatal_error_code == "connect_failed"
        result = await irc._standalone_send(cfg, "#test", "hello")
        assert "error" in result and "connect failed" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_loopback_tls_connect_and_standalone_send(self, monkeypatch, tmp_path):
        cert_path, key_path = _self_signed_loopback_cert(tmp_path)
        monkeypatch.setattr("gateway.status.acquire_scoped_lock", lambda *a, **k: (True, None))
        server_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_ssl.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
        received: list[str] = []

        async def serve(reader, writer):
            try:
                while line := (await reader.readline()).decode("utf-8", errors="replace").strip():
                    received.append(line)
                    if line.startswith("USER "):
                        writer.write(b":srv 001 hermes :Welcome\r\n")
                        await writer.drain()
                    elif line.startswith("QUIT"):
                        break
            finally:
                writer.close()

        server = await asyncio.start_server(serve, "127.0.0.1", 0, ssl=server_ssl)
        base = {"server": "127.0.0.1", "port": server.sockets[0].getsockname()[1], "use_tls": True, "nickname": "hermes", "channel": "#test"}
        try:
            default_cfg = PlatformConfig(enabled=True, extra=dict(base))
            assert await irc.IRCAdapter(default_cfg).connect() is False
            assert "error" in await irc._standalone_send(default_cfg, "bob", "hi")

            for label, opt in (("ca_bundle", {"ca_bundle": str(cert_path)}), ("allow_invalid_ssl", {"allow_invalid_ssl": True})):
                cfg = PlatformConfig(enabled=True, extra={**base, **opt})
                adapter = irc.IRCAdapter(cfg)
                assert await adapter.connect() is True
                await adapter.disconnect()
                assert (await irc._standalone_send(cfg, "bob", f"via {label}"))["success"] is True
        finally:
            server.close()

        assert {"PRIVMSG bob :via ca_bundle", "PRIVMSG bob :via allow_invalid_ssl"} <= set(received)


class TestEnvEnablementAndMultiplexScope:

    @pytest.mark.parametrize("ca_raw, invalid_raw, expected", [
        ("~/custom-ca.pem", "on", {"ca_bundle": os.path.expanduser("~/custom-ca.pem"), "allow_invalid_ssl": True}),
        ("~/custom-ca.pem", "off", {"ca_bundle": os.path.expanduser("~/custom-ca.pem"), "allow_invalid_ssl": False}),
        ("", "treu", {"allow_invalid_ssl": False}),
        ("   ", "", {}),
    ])
    def test_env_enablement_tls_options(self, monkeypatch, ca_raw, invalid_raw, expected):
        monkeypatch.setenv("IRC_SERVER", "irc.example.org")
        monkeypatch.setenv("IRC_CHANNEL", "#x")
        monkeypatch.setenv("IRC_CA_BUNDLE", ca_raw)
        monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", invalid_raw)
        seed = irc._env_enablement()
        assert {k: seed[k] for k in ("ca_bundle", "allow_invalid_ssl") if k in seed} == expected

    @pytest.mark.asyncio
    async def test_multiplex_scope_isolates_tls_options(self, monkeypatch):
        import agent.secret_scope as ss

        monkeypatch.setenv("IRC_SERVER", "default.example")
        monkeypatch.setenv("IRC_CHANNEL", "#default")
        monkeypatch.setenv("IRC_CA_BUNDLE", "/default/ca.pem")
        monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", "true")
        captured = []

        async def fake_open(host, port, *, ssl=None):
            captured.append(ssl)
            raise OSError("stop")

        monkeypatch.setattr(irc.asyncio, "open_connection", fake_open)
        for scope, exp_seed in (
            ({"IRC_SERVER": "own.example", "IRC_CHANNEL": "#own"}, {}),
            ({"IRC_SERVER": "own.example", "IRC_CHANNEL": "#own", "IRC_CA_BUNDLE": "~/own-ca.pem", "IRC_ALLOW_INVALID_SSL": "yes"},
             {"ca_bundle": os.path.expanduser("~/own-ca.pem"), "allow_invalid_ssl": True}),
        ):
            captured.clear()
            ss.set_multiplex_active(True)
            token = ss.set_secret_scope(scope)
            try:
                seed = irc._env_enablement()
                adapter = irc.IRCAdapter(PlatformConfig(enabled=True, extra={}))
                await irc._standalone_send(PlatformConfig(enabled=True, extra={}), "#own", "hi")
            finally:
                ss.reset_secret_scope(token)
                ss.set_multiplex_active(False)
            assert {k: seed[k] for k in ("ca_bundle", "allow_invalid_ssl") if k in seed} == exp_seed
            assert (adapter.ca_bundle, adapter.allow_invalid_ssl) == (exp_seed.get("ca_bundle", ""), exp_seed.get("allow_invalid_ssl", False))
            assert captured and captured[0].verify_mode == (ssl.CERT_NONE if exp_seed.get("allow_invalid_ssl") else ssl.CERT_REQUIRED)


class TestInteractiveSetupTLS:

    @staticmethod
    def _run_setup(monkeypatch, prompts: list[str], yes_no: list[bool]) -> list[str]:
        from hermes_cli import cli_output, setup as setup_mod

        warnings: list[str] = []
        p_iter, yn_iter = iter(prompts), iter(yes_no)
        yn = lambda *_a, **_k: next(yn_iter)
        monkeypatch.setattr(cli_output, "prompt", lambda _q, default=None, password=False: next(p_iter) or (default or ""))
        monkeypatch.setattr(cli_output, "prompt_yes_no", yn)
        monkeypatch.setattr(setup_mod, "prompt_yes_no", yn)
        monkeypatch.setattr(cli_output, "print_warning", warnings.append)
        irc.interactive_setup()
        return warnings

    @pytest.mark.parametrize("prompts, yes_no, exp_ca, exp_invalid, warned", [
        (["irc.example.org", "", "hermes-bot", "#hermes", ""], [True, False, False, False, False, False], "", "false", False),
        (["irc.example.org", "~/private-ca.pem", "", "hermes-bot", "#hermes", ""], [True, True, False, False, False], "~/private-ca.pem", "false", False),
        (["irc.example.org", "", "hermes-bot", "#hermes", ""], [True, False, True, False, False, False], "", "true", True),
    ])
    def test_tls_setup_branches(self, monkeypatch, prompts, yes_no, exp_ca, exp_invalid, warned):
        from hermes_cli.config import get_env_value

        warnings = self._run_setup(monkeypatch, prompts, yes_no)
        assert get_env_value("IRC_USE_TLS") == "true"
        assert (get_env_value("IRC_CA_BUNDLE") or "") == exp_ca
        assert get_env_value("IRC_ALLOW_INVALID_SSL") == exp_invalid
        assert irc._allow_invalid_ssl({"allow_invalid_ssl": True}) is (exp_invalid == "true")
        assert (irc._INVALID_SSL_WARNING in warnings) is warned

    def test_tls_reconfigure_keeps_or_clears_saved_ca_bundle(self, monkeypatch):
        from hermes_cli.config import get_env_value, save_env_value

        save_env_value("IRC_CA_BUNDLE", "/old-ca.pem")
        for prompts, yes_no, exp_ca, exp_invalid, warned in (
            (["irc.example.org", "", "", "hermes-bot", "#hermes", ""], [True, True, False, False, False], "/old-ca.pem", "false", False),
            (["irc.example.org", "", "hermes-bot", "#hermes", ""], [True, True, False, True, False, False, False], "", "true", True),
            (["irc.example.org", "", "hermes-bot", "#hermes", ""], [True, True, False, False, False, False, False], "", "false", False),
        ):
            warnings = self._run_setup(monkeypatch, prompts, yes_no)
            assert (get_env_value("IRC_CA_BUNDLE") or "") == exp_ca
            assert get_env_value("IRC_ALLOW_INVALID_SSL") == exp_invalid
            assert (irc._INVALID_SSL_WARNING in warnings) is warned
