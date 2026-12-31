"""WeCom native voice bubbles: best-effort AMR transcode on ``send_voice`` (#146).

The plugin only accepts AMR for WeCom voice messages, while core TTS now
delivers MP3/OGG. These tests cover the ffmpeg helper contract (sidecar
output, validation, failure fallbacks), the ``HERMES_WECOM_VOICE_TRANSCODE``
toggle, the adapter's prepare/fallback paths, and ``send_voice`` end to end.
"""

from __future__ import annotations

import shutil
import subprocess
import wave
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gateway.config import PlatformConfig


AMR_HEADER = b"#!AMR\n"
FAKE_AMR = AMR_HEADER + b"\x3c\x00\x00\x00" * 8


def _adapter():
    from wecom_plugin.adapter import WeComAdapter

    return WeComAdapter(PlatformConfig(enabled=True))


def _ffmpeg_supports_amrnb() -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    try:
        out = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "libopencore_amrnb" in (out.stdout or "")


class TestVoiceTranscodeHelper:
    def test_ffmpeg_missing_returns_none_without_running_it(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        monkeypatch.setattr(wecom_media.shutil, "which", lambda _name: None)

        def _boom(*args, **kwargs):
            raise AssertionError("subprocess.run must not run without ffmpeg")

        monkeypatch.setattr(wecom_media.subprocess, "run", _boom)
        assert wecom_media._transcode_voice_to_amr(b"OggS-audio", "audio/ogg") is None

    def test_ffmpeg_sidecar_output_is_validated_and_cleaned_up(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        monkeypatch.setattr(wecom_media.shutil, "which", lambda _name: "/usr/bin/ffmpeg")
        seen = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            src = cmd[cmd.index("-i") + 1]
            dst = cmd[-1]
            seen["src"], seen["dst"] = src, dst
            with open(src, "rb") as handle:
                seen["source_bytes"] = handle.read()
            with open(dst, "wb") as handle:
                handle.write(FAKE_AMR)
            return SimpleNamespace(returncode=0, stderr=b"")

        monkeypatch.setattr(wecom_media.subprocess, "run", fake_run)
        result = wecom_media._transcode_voice_to_amr(b"OggS-source-bytes", "audio/ogg")

        assert result == FAKE_AMR
        assert seen["source_bytes"] == b"OggS-source-bytes"
        assert seen["src"] != seen["dst"]
        assert seen["src"].endswith((".ogg", ".oga"))
        cmd = seen["cmd"]
        assert "-c:a" in cmd and cmd[cmd.index("-c:a") + 1] == "libopencore_amrnb"
        assert cmd[cmd.index("-ar") + 1] == "8000"
        assert cmd[cmd.index("-ac") + 1] == "1"
        assert cmd[cmd.index("-f") + 1] == "amr"
        # The temp sidecar directory is removed after the encode.
        assert not any(__import__("pathlib").Path(path).exists() for path in (seen["src"], seen["dst"]))

    @pytest.mark.parametrize(
        "returncode, output, stderr",
        [
            (1, None, b"Unknown encoder 'libopencore_amrnb'"),
            (0, b"not-amr", b""),
            (0, AMR_HEADER, b""),
            (0, None, b""),
        ],
    )
    def test_failed_or_invalid_encode_returns_none(self, monkeypatch, returncode, output, stderr):
        from wecom_plugin import media as wecom_media

        monkeypatch.setattr(wecom_media.shutil, "which", lambda _name: "/usr/bin/ffmpeg")

        def fake_run(cmd, **kwargs):
            if output is not None:
                with open(cmd[-1], "wb") as handle:
                    handle.write(output)
            return SimpleNamespace(returncode=returncode, stderr=stderr)

        monkeypatch.setattr(wecom_media.subprocess, "run", fake_run)
        assert wecom_media._transcode_voice_to_amr(b"OggS-source", "audio/ogg") is None

    def test_timeout_returns_none_instead_of_raising(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        monkeypatch.setattr(wecom_media.shutil, "which", lambda _name: "/usr/bin/ffmpeg")

        def fake_run(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1))

        monkeypatch.setattr(wecom_media.subprocess, "run", fake_run)
        assert wecom_media._transcode_voice_to_amr(b"OggS-source", "audio/ogg") is None

    def test_toggle_defaults_on_and_accepts_disable_spellings(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        monkeypatch.delenv("HERMES_WECOM_VOICE_TRANSCODE", raising=False)
        assert wecom_media._voice_transcode_enabled() is True
        for value in ("0", "false", "FALSE", "no", "off", " Off "):
            monkeypatch.setenv("HERMES_WECOM_VOICE_TRANSCODE", value)
            assert wecom_media._voice_transcode_enabled() is False, value
        for value in ("1", "true", "yes", "on"):
            monkeypatch.setenv("HERMES_WECOM_VOICE_TRANSCODE", value)
            assert wecom_media._voice_transcode_enabled() is True, value


class TestPrepareOutboundVoice:
    @pytest.mark.asyncio
    async def test_voice_intent_transcodes_and_stays_a_voice(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        adapter = _adapter()
        adapter._load_outbound_media = AsyncMock(return_value=(b"OggS-opus", "audio/ogg", "tts_reply_1.ogg"))
        calls = []

        def fake_transcode(data, content_type):
            calls.append((data, content_type))
            return FAKE_AMR

        monkeypatch.setattr(wecom_media, "_transcode_voice_to_amr", fake_transcode)

        prepared = await adapter._prepare_outbound_media("tts_reply_1.ogg", as_voice=True)

        assert calls == [(b"OggS-opus", "audio/ogg")]
        assert prepared["data"] == FAKE_AMR
        assert prepared["content_type"] == "audio/amr"
        assert prepared["file_name"] == "tts_reply_1.amr"
        assert prepared["detected_type"] == "voice"
        assert prepared["final_type"] == "voice"
        assert prepared["downgraded"] is False
        assert prepared["rejected"] is False

    @pytest.mark.asyncio
    async def test_document_intent_never_transcodes_audio(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        adapter = _adapter()
        adapter._load_outbound_media = AsyncMock(return_value=(b"ID3-mp3", "audio/mpeg", "song.mp3"))

        def _boom(*args, **kwargs):
            raise AssertionError("send_document must not transcode audio to voice")

        monkeypatch.setattr(wecom_media, "_transcode_voice_to_amr", _boom)

        prepared = await adapter._prepare_outbound_media("song.mp3", as_voice=False)

        assert prepared["data"] == b"ID3-mp3"
        assert prepared["final_type"] == "file"
        assert prepared["downgraded"] is True
        assert "AMR" in prepared["downgrade_note"]

    @pytest.mark.asyncio
    async def test_env_toggle_disables_transcode(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        adapter = _adapter()
        adapter._load_outbound_media = AsyncMock(return_value=(b"OggS-opus", "audio/ogg", "reply.ogg"))
        monkeypatch.setenv("HERMES_WECOM_VOICE_TRANSCODE", "0")

        def _boom(*args, **kwargs):
            raise AssertionError("disabled transcode must not invoke ffmpeg")

        monkeypatch.setattr(wecom_media, "_transcode_voice_to_amr", _boom)

        prepared = await adapter._prepare_outbound_media("reply.ogg", as_voice=True)

        assert prepared["final_type"] == "file"
        assert prepared["downgraded"] is True
        assert "AMR" in prepared["downgrade_note"]

    @pytest.mark.asyncio
    async def test_transcode_failure_falls_back_to_file_downgrade(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        adapter = _adapter()
        adapter._load_outbound_media = AsyncMock(return_value=(b"OggS-opus", "audio/ogg", "reply.ogg"))
        monkeypatch.setattr(wecom_media, "_transcode_voice_to_amr", lambda *a, **k: None)

        prepared = await adapter._prepare_outbound_media("reply.ogg", as_voice=True)

        assert prepared["data"] == b"OggS-opus"
        assert prepared["content_type"] == "audio/ogg"
        assert prepared["file_name"] == "reply.ogg"
        assert prepared["final_type"] == "file"
        assert prepared["downgraded"] is True
        assert "AMR" in prepared["downgrade_note"]

    @pytest.mark.asyncio
    async def test_already_amr_is_not_transcoded(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        adapter = _adapter()
        adapter._load_outbound_media = AsyncMock(return_value=(FAKE_AMR, "audio/amr", "voice.amr"))
        monkeypatch.setattr(
            wecom_media, "_transcode_voice_to_amr", lambda *a, **k: (_ for _ in ()).throw(AssertionError("AMR input needs no transcode"))
        )

        prepared = await adapter._prepare_outbound_media("voice.amr", as_voice=True)

        assert prepared["data"] == FAKE_AMR
        assert prepared["final_type"] == "voice"
        assert prepared["downgraded"] is False

    @pytest.mark.asyncio
    async def test_send_voice_uploads_amr_as_voice_end_to_end(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        adapter = _adapter()
        adapter._load_outbound_media = AsyncMock(return_value=(b"ID3-mp3", "audio/mpeg", "tts_reply_2.mp3"))
        adapter._upload_media_bytes = AsyncMock(return_value={"media_id": "media-9", "type": "voice"})
        adapter._send_media_message = AsyncMock(return_value={"headers": {"req_id": "req-9"}, "errcode": 0})
        monkeypatch.setattr(wecom_media, "_transcode_voice_to_amr", lambda data, content_type: FAKE_AMR)

        result = await adapter.send_voice("chat-1", "tts_reply_2.mp3")

        assert result.success is True
        adapter._upload_media_bytes.assert_awaited_once_with(FAKE_AMR, "voice", "tts_reply_2.amr")
        adapter._send_media_message.assert_awaited_once_with("chat-1", "voice", "media-9")

    @pytest.mark.asyncio
    async def test_send_voice_falls_back_to_file_upload_when_ffmpeg_missing(self, monkeypatch):
        from wecom_plugin import media as wecom_media

        adapter = _adapter()
        adapter._load_outbound_media = AsyncMock(return_value=(b"ID3-mp3", "audio/mpeg", "reply.mp3"))
        adapter._upload_media_bytes = AsyncMock(return_value={"media_id": "media-3", "type": "file"})
        adapter._send_media_message = AsyncMock(return_value={"headers": {"req_id": "req-3"}, "errcode": 0})
        adapter._send_followup_markdown = AsyncMock(return_value=None)
        monkeypatch.setattr(wecom_media.shutil, "which", lambda _name: None)
        not_transcoded = []

        async def capture_followup(chat_id, text, reply_to=None):
            not_transcoded.append(text)

        adapter._send_followup_markdown = AsyncMock(side_effect=capture_followup)

        result = await adapter.send_voice("chat-1", "reply.mp3")

        assert result.success is True
        args = adapter._upload_media_bytes.await_args.args
        assert args[0] == b"ID3-mp3"
        assert args[1] == "file"
        assert adapter._send_media_message.await_args.args == ("chat-1", "file", "media-3")
        assert any("AMR" in text for text in not_transcoded)


@pytest.mark.skipif(not _ffmpeg_supports_amrnb(), reason="ffmpeg with libopencore_amrnb is not available")
def test_real_ffmpeg_transcodes_wav_to_wecom_amr(tmp_path):
    """Real encode through the system ffmpeg: output must be valid AMR-NB."""
    from wecom_plugin import media as wecom_media

    work = tmp_path / "work"
    work.mkdir()
    wav_path = work / "tone.wav"
    with wave.open(str(wav_path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * 800)  # 0.1s of silence

    amr = wecom_media._transcode_voice_to_amr(wav_path.read_bytes(), "audio/wav")

    assert amr is not None
    assert amr.startswith(AMR_HEADER)
    assert len(amr) > len(AMR_HEADER)
    # AMR-NB stores 12-byte speech frames after the 6-byte magic.
    assert (len(amr) - len(AMR_HEADER)) % 12 == 0
    # The input file was not modified and no sidecar leaked next to it.
    assert [p.name for p in work.iterdir()] == ["tone.wav"]


@pytest.mark.skipif(not _ffmpeg_supports_amrnb(), reason="ffmpeg with libopencore_amrnb is not available")
@pytest.mark.asyncio
async def test_real_ffmpeg_prepare_outbound_voice_reaches_voice_type(tmp_path):
    """End to end through _prepare_outbound_media with the system ffmpeg."""
    work = tmp_path / "work"
    work.mkdir()
    wav_path = work / "tone.wav"
    with wave.open(str(wav_path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * 800)

    prepared = await _adapter()._prepare_outbound_media(str(wav_path), as_voice=True)

    assert prepared["detected_type"] == "voice"
    assert prepared["final_type"] == "voice"
    assert prepared["downgraded"] is False
    assert prepared["content_type"] == "audio/amr"
    assert prepared["file_name"] == "tone.amr"
    assert prepared["data"].startswith(AMR_HEADER)
