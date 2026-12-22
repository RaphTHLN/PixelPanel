"""Tests pour le module panel.loop."""

import subprocess
import sys

import pytest

from panel.config import (
    CLOCK_DURATION,
    COUNTER_DURATION,
    REFRESH_INTERVAL,
)
from panel.loop import build_pipeline


def test_build_pipeline_clock() -> None:
    """Mode clock : 1 seule étape avec temporisation fixe."""
    pipeline = build_pipeline("clock")
    assert len(pipeline) == 1
    assert pipeline[0].name == "clock"
    assert pipeline[0].fixed_sleep == CLOCK_DURATION


def test_build_pipeline_members() -> None:
    """Mode members : 1 étape avec attente de rafraîchissement Discord."""
    pipeline = build_pipeline("members")
    assert len(pipeline) == 1
    assert pipeline[0].name == "members"
    assert pipeline[0].wait_refresh_type == "members"


def test_build_pipeline_tiktok() -> None:
    """Mode tiktok : 1 étape avec attente de rafraîchissement TikTok."""
    pipeline = build_pipeline("tiktok")
    assert len(pipeline) == 1
    assert pipeline[0].name == "tiktok"
    assert pipeline[0].wait_refresh_type == "tiktok"


def test_build_pipeline_both() -> None:
    """Mode both : alternance horloge et membres Discord."""
    pipeline = build_pipeline("both")
    assert len(pipeline) == 2
    assert pipeline[0].name == "clock"
    assert pipeline[0].fixed_sleep == CLOCK_DURATION
    assert pipeline[1].name == "members"
    assert pipeline[1].timed_duration == COUNTER_DURATION


def test_build_pipeline_all() -> None:
    """Mode all : cycle complet horloge, Discord et TikTok."""
    pipeline = build_pipeline("all")
    assert len(pipeline) == 3
    assert pipeline[0].name == "clock"
    assert pipeline[1].name == "members"
    assert pipeline[2].name == "tiktok"
    assert pipeline[1].timed_duration == COUNTER_DURATION
    assert pipeline[2].timed_duration == COUNTER_DURATION


def test_build_pipeline_scene() -> None:
    """Mode scene : validation des calques et durée de rafraîchissement."""
    layers = [{"type": "text", "x": 0, "y": 0, "text": "Test"}]
    pipeline = build_pipeline("scene", layers)
    assert len(pipeline) == 1
    assert pipeline[0].name == "scene"
    assert pipeline[0].fixed_sleep == REFRESH_INTERVAL

    with pytest.raises(ValueError, match="Aucun calque défini"):
        build_pipeline("scene", None)
    with pytest.raises(ValueError, match="Aucun calque défini"):
        build_pipeline("scene", [])


def test_build_pipeline_invalid() -> None:
    """Mode inconnu lève ValueError."""
    with pytest.raises(ValueError, match="Mode d'affichage inconnu"):
        build_pipeline("unknown_mode")


def test_cancellable_sleep_stop_event() -> None:
    """cancellable_sleep s'interrompt immédiatement quand stop_event est activé."""
    import asyncio
    from panel.loop import cancellable_sleep

    async def _run() -> None:
        stop_event = asyncio.Event()

        async def trigger() -> None:
            await asyncio.sleep(0.05)
            stop_event.set()

        asyncio.create_task(trigger())
        interrupted = await cancellable_sleep(5.0, stop_event)
        assert interrupted is True
        assert stop_event.is_set()

    asyncio.run(_run())


def test_cancellable_sleep_flash_queue() -> None:
    """cancellable_sleep s'interrompt immédiatement quand un message flash arrive."""
    import asyncio
    from panel.loop import cancellable_sleep

    async def _run() -> None:
        stop_event = asyncio.Event()
        queue: asyncio.Queue = asyncio.Queue()

        async def put_flash() -> None:
            await asyncio.sleep(0.05)
            queue.put_nowait({"text": "Alerte!", "duration": 5})

        asyncio.create_task(put_flash())
        interrupted = await cancellable_sleep(5.0, stop_event, queue)
        assert interrupted is True
        item = await queue.get()
        assert item["text"] == "Alerte!"

    asyncio.run(_run())


def test_refresh_tiktok_stale_on_error(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Si la récupération TikTok échoue, la source est marquée stale et émet source_stale."""
    import asyncio
    from unittest.mock import MagicMock
    from panel.loop import DisplayContext, refresh_tiktok

    async def _run() -> None:
        def mock_fail():
            raise ValueError("Profil introuvable")

        monkeypatch.setattr("panel.loop.fetch_tiktok_follower_count", mock_fail)

        mock_conn = MagicMock()
        ctx = DisplayContext(connection=mock_conn, cached_tiktok_count=12345)

        result = await refresh_tiktok(ctx)
        assert result is None
        assert ctx.cached_tiktok_count is None
        assert ctx.tiktok_stale is True

        captured = capsys.readouterr().out
        assert '@@EVENT {"event": "source_stale", "source": "tiktok"' in captured
        assert '@@EVENT {"event": "counts", "tiktok": "N/A"}' in captured

    asyncio.run(_run())


@pytest.mark.parametrize(
    "body,sent",
    [
        ("pass", b""),  # interruption : quitter même si stdin reste ouvert
        ("await stop.wait()", b"stop\n"),
    ],
)
def test_listen_stdin_never_blocks_exit(body: str, sent: bytes) -> None:
    """Le processus quitte alors que l’app garde son pipe stdin ouvert."""
    code = (
        "import asyncio\n"
        "from panel.loop import listen_stdin\n"
        "async def main():\n"
        "    stop = asyncio.Event()\n"
        "    listen_stdin(stop)\n"
        f"    {body}\n"
        "asyncio.run(main())\n"
    )
    process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE)
    try:
        process.stdin.write(sent)
        process.stdin.flush()
        assert process.wait(timeout=10) == 0
    finally:
        process.kill()
        process.stdin.close()
