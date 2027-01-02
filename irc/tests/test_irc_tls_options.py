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
    """Generate an ephemeral self-signed CA/server certificate valid for 127.0.0.1."""
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.datetime.now(datetime.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_path / "ca-and-server.pem"
    key_path = tmp_path / "server.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption())
    )
    return cert_path, key_path


class TestAllowInvalidSSLParsing:

    def test_defaults_to_false(self):
        assert irc._allow_invalid_ssl({}) is False
        assert irc.IRCAdapter(_tls_config()).allow_invalid_ssl is False

    @pytest.mark.parametrize("source", ["env", "config"])
    @pytest.mark.parametrize("value, expected, warned", [
        ("1", True, False), ("true", True, False), ("TRUE", True, False), ("yes", True, False),
        ("on", True, False), (" ON ", True, False),
        ("0", False, False), ("false", False, False), ("no", False, False), ("off", False, False),
        (" FALSE ", False, False),
        ("treu", False, True), ("enabled", False, True), ("none", False, True), ("2", False, True),
    ])
    def test_fail_closed_parsing(self, monkeypatch, caplog, source, value, expected, warned):
        extra = {}
        if source == "env":
            monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", value)
            extra["allow_invalid_ssl"] = True  # env outranks config.yaml, valid or not
        else:
            extra["allow_invalid_ssl"] = value
        with caplog.at_level(logging.WARNING):
            result = irc._allow_invalid_ssl(extra)
        assert result is expected
        assert any("certificate verification stays on" in r.getMessage() for r in caplog.records) is warned

    @pytest.mark.parametrize("value, expected, warned", [
        (True, True, False), (False, False, False), (1, True, False), (0, False, False),
        (None, False, False), ("", False, False), ("   ", False, False), (2, False, True),
    ])
    def test_yaml_values(self, caplog, value, expected, warned):
        with caplog.at_level(logging.WARNING):
            assert irc._allow_invalid_ssl({"allow_invalid_ssl": value}) is expected
        assert any("certificate verification stays on" in r.getMessage() for r in caplog.records) is warned

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_blank_env_falls_through_to_extra(self, monkeypatch, blank):
        monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", blank)
        assert irc._allow_invalid_ssl({"allow_invalid_ssl": True}) is True
        assert irc.IRCAdapter(_tls_config(allow_invalid_ssl=True)).allow_invalid_ssl is True

    def test_env_false_overrides_extra_true(self, monkeypatch):
        monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", "false")
        assert irc._allow_invalid_ssl({"allow_invalid_ssl": True}) is False
        assert irc.IRCAdapter(_tls_config(allow_invalid_ssl=True)).allow_invalid_ssl is False


class TestCABundleResolution:

    def test_defaults_to_empty(self):
        assert irc._ca_bundle({}) == ""
        assert irc._ca_bundle({"ca_bundle": None}) == ""
        assert irc._ca_bundle({"ca_bundle": "   "}) == ""
        assert irc.IRCAdapter(_tls_config()).ca_bundle == ""

    def test_env_overrides_extra_and_expands_tilde(self, monkeypatch):
        monkeypatch.setenv("IRC_CA_BUNDLE", " ~/env-ca.pem ")
        expected = os.path.expanduser("~/env-ca.pem")
        assert irc._ca_bundle({"ca_bundle": "~/yaml-ca.pem"}) == expected
        assert irc.IRCAdapter(_tls_config(ca_bundle="~/yaml-ca.pem")).ca_bundle == expected

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_blank_env_falls_through_to_extra_and_expands_tilde(self, monkeypatch, blank):
        monkeypatch.setenv("IRC_CA_BUNDLE", blank)
        expected = os.path.expanduser("~/yaml-ca.pem")
        assert irc._ca_bundle({"ca_bundle": " ~/yaml-ca.pem "}) == expected
        assert irc.IRCAdapter(_tls_config(ca_bundle="~/yaml-ca.pem")).ca_bundle == expected


class TestSSLContextAndWarning:

    def test_plaintext_returns_none_and_does_not_warn(self, caplog):
        with caplog.at_level(logging.WARNING):
            ctx = irc._ssl_ctx(False, ca_bundle="/nonexistent/ca.pem", allow_invalid_ssl=True)
        assert ctx is None
        assert caplog.records == []

    def test_default_context_verifies(self):
        ctx = irc._ssl_ctx(True)
        assert isinstance(ctx, ssl.SSLContext)
        assert ctx.check_hostname is True
        assert ctx.verify_mode == ssl.CERT_REQUIRED

    def test_ca_bundle_passed_to_create_default_context(self, monkeypatch):
        seen = []
        real = ssl.create_default_context

        def spy(*args, **kwargs):
            seen.append(kwargs.get("cafile"))
            return real()

        monkeypatch.setattr(irc.ssl, "create_default_context", spy)
        ctx = irc._ssl_ctx(True, ca_bundle="/etc/ssl/custom-ca.pem")
        assert seen == ["/etc/ssl/custom-ca.pem"]
        assert ctx.check_hostname is True
        assert ctx.verify_mode == ssl.CERT_REQUIRED

    def test_allow_invalid_ssl_disables_verification_and_warns_once(self, caplog):
        with caplog.at_level(logging.WARNING):
            ctx1 = irc._ssl_ctx(True, ca_bundle="/nonexistent/ca.pem", allow_invalid_ssl=True)
            ctx2 = irc._ssl_ctx(True, allow_invalid_ssl=True)
        for ctx in (ctx1, ctx2):
            assert ctx.check_hostname is False
            assert ctx.verify_mode == ssl.CERT_NONE
        warnings = [r.getMessage() for r in caplog.records if irc._INVALID_SSL_WARNING in r.getMessage()]
        assert len(warnings) == 1

    @pytest.mark.asyncio
    async def test_missing_ca_bundle_fails_cleanly_in_connect_and_standalone(self, monkeypatch, tmp_path):
        monkeypatch.setattr("gateway.status.acquire_scoped_lock", lambda *a, **k: (True, None))
        missing = str(tmp_path / "does-not-exist.pem")
        cfg = _tls_config(ca_bundle=missing)
        adapter = irc.IRCAdapter(cfg)
        assert await adapter.connect() is False
        assert adapter.fatal_error_code == "connect_failed"

        result = await irc._standalone_send(cfg, "#test", "hello")
        assert "error" in result and "connect failed" in result["error"].lower()


class TestTLSWiringAndLoopbackHandshake:

    @pytest.mark.asyncio
    async def test_standalone_send_ignores_tls_options_when_plaintext(self, monkeypatch):
        monkeypatch.setenv("IRC_USE_TLS", "false")
        monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", "true")
        monkeypatch.setenv("IRC_CA_BUNDLE", "/nonexistent/ca.pem")
        seen = []

        async def fake_open(host, port, *, ssl=None):
            seen.append(ssl)
            raise OSError("stop after capturing ssl")

        monkeypatch.setattr(irc.asyncio, "open_connection", fake_open)
        await irc._standalone_send(_tls_config(), "#test", "hi")
        assert seen == [None]

    @pytest.mark.asyncio
    async def test_loopback_tls_connect_and_standalone_send(self, monkeypatch, tmp_path):
        """Real TLS handshake against a self-signed loopback IRC server: default fails, ca_bundle and
        allow_invalid_ssl both connect and deliver."""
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
        port = server.sockets[0].getsockname()[1]
        base = {"server": "127.0.0.1", "port": port, "use_tls": True, "nickname": "hermes", "channel": "#test"}
        try:
            # 1. Default TLS rejects the untrusted self-signed cert.
            default_cfg = PlatformConfig(enabled=True, extra=dict(base))
            assert await irc.IRCAdapter(default_cfg).connect() is False
            assert "error" in await irc._standalone_send(default_cfg, "bob", "hi")

            # 2. Custom CA bundle verifies the self-signed cert and succeeds in both paths.
            ca_cfg = PlatformConfig(enabled=True, extra={**base, "ca_bundle": str(cert_path)})
            adapter = irc.IRCAdapter(ca_cfg)
            assert await adapter.connect() is True
            await adapter.disconnect()
            assert (await irc._standalone_send(ca_cfg, "bob", "via ca_bundle"))["success"] is True

            # 3. allow_invalid_ssl succeeds without a CA bundle in both paths.
            invalid_cfg = PlatformConfig(enabled=True, extra={**base, "allow_invalid_ssl": True})
            adapter = irc.IRCAdapter(invalid_cfg)
            assert await adapter.connect() is True
            await adapter.disconnect()
            assert (await irc._standalone_send(invalid_cfg, "bob", "via allow_invalid_ssl"))["success"] is True
        finally:
            server.close()

        assert "PRIVMSG bob :via ca_bundle" in received
        assert "PRIVMSG bob :via allow_invalid_ssl" in received


class TestEnvEnablementAndMultiplexScope:

    @pytest.mark.parametrize("raw, expected", [("on", True), ("true", True), ("off", False), ("treu", False)])
    def test_env_enablement_seeds_tls_options(self, monkeypatch, raw, expected):
        monkeypatch.setenv("IRC_SERVER", "irc.example.org")
        monkeypatch.setenv("IRC_CHANNEL", "#x")
        monkeypatch.setenv("IRC_CA_BUNDLE", "~/custom-ca.pem")
        monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", raw)
        seed = irc._env_enablement()
        assert seed["ca_bundle"] == os.path.expanduser("~/custom-ca.pem")
        assert seed["allow_invalid_ssl"] is expected

    def test_env_enablement_omits_unset_or_blank_tls_options(self, monkeypatch):
        monkeypatch.setenv("IRC_SERVER", "irc.example.org")
        monkeypatch.setenv("IRC_CHANNEL", "#x")
        monkeypatch.setenv("IRC_CA_BUNDLE", "   ")
        monkeypatch.setenv("IRC_ALLOW_INVALID_SSL", "")
        seed = irc._env_enablement()
        assert "ca_bundle" not in seed and "allow_invalid_ssl" not in seed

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
        cases = [
            ({"IRC_SERVER": "own.example", "IRC_CHANNEL": "#own"}, "", False),
            ({"IRC_SERVER": "own.example", "IRC_CHANNEL": "#own",
              "IRC_CA_BUNDLE": "~/own-ca.pem", "IRC_ALLOW_INVALID_SSL": "yes"},
             os.path.expanduser("~/own-ca.pem"), True),
        ]
        for scope, expected_ca, expected_invalid in cases:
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
            assert ("ca_bundle" in seed) is bool(expected_ca)
            assert ("allow_invalid_ssl" in seed) is expected_invalid
            assert seed.get("ca_bundle", "") == expected_ca
            assert seed.get("allow_invalid_ssl", False) is expected_invalid
            assert (adapter.ca_bundle, adapter.allow_invalid_ssl) == (expected_ca, expected_invalid)
            assert captured and captured[0].verify_mode == (ssl.CERT_NONE if expected_invalid else ssl.CERT_REQUIRED)


class TestInteractiveSetupTLS:

    @staticmethod
    def _run_setup(monkeypatch, prompts: list[str], yes_no: list[bool]) -> list[str]:
        from hermes_cli import cli_output, setup as setup_mod

        warnings: list[str] = []
        p_iter, yn_iter = iter(prompts), iter(yes_no)
        yn = lambda *_a, **_k: next(yn_iter)
        # Mirror cli_output.prompt: blank input returns default when one is provided.
        monkeypatch.setattr(cli_output, "prompt", lambda _q, default=None, password=False: next(p_iter) or (default or ""))
        monkeypatch.setattr(cli_output, "prompt_yes_no", yn)
        monkeypatch.setattr(setup_mod, "prompt_yes_no", yn)
        monkeypatch.setattr(cli_output, "print_warning", warnings.append)
        irc.interactive_setup()
        return warnings

    def test_tls_default_system_cas_persists_false_invalid_ssl(self, monkeypatch):
        from hermes_cli.config import get_env_value

        warnings = self._run_setup(
            monkeypatch,
            prompts=["irc.example.org", "", "hermes-bot", "#hermes", ""],
            yes_no=[True, False, False, False, False, False],  # tls=Y, ca=N, invalid=N, pass=N, nickserv=N, allow_all=N
        )
        assert get_env_value("IRC_USE_TLS") == "true"
        assert not get_env_value("IRC_CA_BUNDLE")
        assert get_env_value("IRC_ALLOW_INVALID_SSL") == "false"
        assert irc._allow_invalid_ssl({"allow_invalid_ssl": True}) is False
        assert irc._INVALID_SSL_WARNING not in warnings

    def test_tls_custom_ca_bundle_skips_invalid_ssl_and_overrides_yaml_bypass(self, monkeypatch):
        from hermes_cli.config import get_env_value

        warnings = self._run_setup(
            monkeypatch,
            prompts=["irc.example.org", "~/private-ca.pem", "", "hermes-bot", "#hermes", ""],
            yes_no=[True, True, False, False, False],  # tls=Y, ca=Y (no invalid prompt), pass=N, nickserv=N, allow_all=N
        )
        assert get_env_value("IRC_CA_BUNDLE") == "~/private-ca.pem"
        assert get_env_value("IRC_ALLOW_INVALID_SSL") == "false"
        assert irc._allow_invalid_ssl({"allow_invalid_ssl": True}) is False
        assert irc._INVALID_SSL_WARNING not in warnings

    def test_tls_allow_invalid_ssl_saves_and_warns(self, monkeypatch):
        from hermes_cli.config import get_env_value

        warnings = self._run_setup(
            monkeypatch,
            prompts=["irc.example.org", "", "hermes-bot", "#hermes", ""],
            yes_no=[True, False, True, False, False, False],  # tls=Y, ca=N, invalid=Y, pass=N, nickserv=N, allow_all=N
        )
        assert get_env_value("IRC_ALLOW_INVALID_SSL") == "true"
        assert irc._INVALID_SSL_WARNING in warnings

    def test_tls_reconfigure_keeps_or_clears_saved_ca_bundle(self, monkeypatch):
        from hermes_cli.config import get_env_value, save_env_value

        save_env_value("IRC_CA_BUNDLE", "/old-ca.pem")
        # Keeping custom CA bundle and pressing Enter preserves the saved path.
        self._run_setup(
            monkeypatch,
            prompts=["irc.example.org", "", "", "hermes-bot", "#hermes", ""],
            yes_no=[True, True, False, False, False],  # tls=Y, ca=Y (Enter keeps default), pass=N, nickserv=N, allow_all=N
        )
        assert get_env_value("IRC_CA_BUNDLE") == "/old-ca.pem"
        assert get_env_value("IRC_ALLOW_INVALID_SSL") == "false"

        # Answering No to custom CA clears it and reaches the self-signed prompt (with IRC_SERVER now set).
        warnings = self._run_setup(
            monkeypatch,
            prompts=["irc.example.org", "", "hermes-bot", "#hermes", ""],
            yes_no=[True, True, False, True, False, False, False],  # reconf=Y, tls=Y, ca=N, invalid=Y, pass=N, ns=N, all=N
        )
        assert not get_env_value("IRC_CA_BUNDLE")
        assert get_env_value("IRC_ALLOW_INVALID_SSL") == "true"
        assert irc._INVALID_SSL_WARNING in warnings

        # Answering No to both returns to system CAs and disables allow_invalid_ssl.
        warnings = self._run_setup(
            monkeypatch,
            prompts=["irc.example.org", "", "hermes-bot", "#hermes", ""],
            yes_no=[True, True, False, False, False, False, False],  # reconf=Y, tls=Y, ca=N, invalid=N, pass=N, ns=N, all=N
        )
        assert not get_env_value("IRC_CA_BUNDLE")
        assert get_env_value("IRC_ALLOW_INVALID_SSL") == "false"
        assert irc._INVALID_SSL_WARNING not in warnings
