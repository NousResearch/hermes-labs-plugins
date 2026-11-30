import threading

import pytest


@pytest.mark.parametrize("hook", ["mirror", "compression"])
def test_shutdown_waits_for_background_curation(hook, monkeypatch):
    from byterover_plugin import ByteRoverMemoryProvider

    provider = ByteRoverMemoryProvider({"auto_extract": True})
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    closing = threading.Event()
    closed = threading.Event()

    def curate(content):
        entered.set()
        release.wait(5)
        finished.set()
        return {"success": True}

    monkeypatch.setattr(provider, "_curate", curate)
    if hook == "mirror":
        provider.on_memory_write("add", "user", "remember the working hours")
    else:
        provider.on_pre_compress([{"role": "user", "content": "remember the working hours"}])
    assert entered.wait(2)

    def close():
        closing.set()
        provider.shutdown()
        closed.set()

    closer = threading.Thread(target=close)
    closer.start()
    try:
        assert closing.wait(2)
        assert not closed.wait(0.1), "shutdown returned while curation was blocked"
    finally:
        release.set()
        closer.join(3)
    assert finished.wait(2)
    assert closed.is_set()
