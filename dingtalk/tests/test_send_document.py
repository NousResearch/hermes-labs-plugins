from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from dingtalk_plugin.adapter import DingTalkAdapter
from gateway.config import PlatformConfig


@pytest.fixture
def file_sender():
    adapter = DingTalkAdapter(PlatformConfig(extra={"file_operator_union_id": "operator"}))
    adapter._get_access_token = AsyncMock(return_value="access-token")
    adapter._conv_file_sdk = SimpleNamespace(
        get_space_with_options_async=AsyncMock(
            return_value=SimpleNamespace(body=SimpleNamespace(space=SimpleNamespace(space_id="space")))
        ),
        send_with_options_async=AsyncMock(),
    )
    signature = SimpleNamespace(
        resource_urls=["https://storage.example/file?signature=private"],
        headers={"x-signed-header": "value"},
    )
    adapter._storage_sdk = SimpleNamespace(
        get_file_upload_info_with_options_async=AsyncMock(
            return_value=SimpleNamespace(body=SimpleNamespace(header_signature_info=signature, upload_key="upload"))
        ),
        commit_file_with_options_async=AsyncMock(
            return_value=SimpleNamespace(body=SimpleNamespace(dentry=SimpleNamespace(id="dentry")))
        ),
    )
    adapter._http_client = SimpleNamespace(put=AsyncMock(return_value=Mock()))
    return adapter


@pytest.mark.asyncio
async def test_send_document_uploads_and_commits_to_requested_conversation(tmp_path, file_sender):
    local_file = tmp_path / "report.csv"
    local_file.write_bytes(b"hello")

    result = await file_sender.send_document("conversation", str(local_file), file_name="files/report.csv")

    assert result.success
    assert result.message_id == "dentry"
    space_request = file_sender._conv_file_sdk.get_space_with_options_async.call_args.args[0]
    assert (space_request.open_conversation_id, space_request.union_id) == ("conversation", "operator")
    space_id, upload, headers, _ = file_sender._storage_sdk.get_file_upload_info_with_options_async.call_args.args
    assert (space_id, upload.protocol, headers.x_acs_dingtalk_access_token) == ("space", "HEADER_SIGNATURE", "access-token")
    precheck = upload.option.pre_check_param
    assert (precheck.name, precheck.parent_id, precheck.size) == ("report.csv", "0", 5)
    assert precheck.md_5 == "5d41402abc4b2a76b9719d911017c592"
    file_sender._http_client.put.assert_awaited_once_with(
        "https://storage.example/file?signature=private", content=b"hello",
        headers={"x-signed-header": "value"}, timeout=60.0, follow_redirects=False,
    )
    commit = file_sender._storage_sdk.commit_file_with_options_async.call_args.args[1]
    assert commit.upload_key == "upload"
    send = file_sender._conv_file_sdk.send_with_options_async.call_args.args[0]
    assert (send.open_conversation_id, send.space_id, send.dentry_id) == ("conversation", "space", "dentry")


@pytest.mark.asyncio
async def test_failed_upload_stops_before_commit_and_hides_signed_url(tmp_path, file_sender):
    local_file = tmp_path / "report.csv"
    local_file.touch()
    file_sender._http_client.put.return_value.raise_for_status.side_effect = RuntimeError(
        "https://storage.example/file?signature=private"
    )

    result = await file_sender.send_document("conversation", str(local_file))

    assert not result.success
    assert "uploading the file" in result.error
    assert "signature=private" not in result.error
    file_sender._storage_sdk.commit_file_with_options_async.assert_not_awaited()
    file_sender._conv_file_sdk.send_with_options_async.assert_not_awaited()


@pytest.mark.asyncio
async def test_caption_failure_does_not_report_file_send_failure(tmp_path, file_sender):
    local_file = tmp_path / "report.csv"
    local_file.touch()
    file_sender.send = AsyncMock(side_effect=RuntimeError("caption failed"))

    result = await file_sender.send_document("conversation", str(local_file), caption="Report")

    assert result.success
    file_sender._conv_file_sdk.send_with_options_async.assert_awaited_once()


@pytest.mark.asyncio
async def test_send_document_requires_configured_operator():
    adapter = DingTalkAdapter(PlatformConfig())
    adapter._get_access_token = AsyncMock()

    result = await adapter.send_document("conversation", "report.csv")

    assert not result.success
    assert "file_operator_union_id" in result.error
    adapter._get_access_token.assert_not_awaited()
