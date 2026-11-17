"""Tests pour le module panel.sources."""

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

from panel.sources import (
    DiscordRateLimitedError,
    TikTokStateParser,
    retry_after_seconds,
)


def test_retry_after_seconds_none_and_empty() -> None:
    """None ou chaîne vide retourne None."""
    assert retry_after_seconds(None) is None
    assert retry_after_seconds("") is None


def test_retry_after_seconds_numeric() -> None:
    """Nombre de secondes sous forme de chaîne entière ou décimale."""
    assert retry_after_seconds("42") == 42.0
    assert retry_after_seconds("1.5") == 1.5
    assert retry_after_seconds("0") == 0.0
    assert retry_after_seconds("-10") == 0.0


def test_retry_after_seconds_http_date() -> None:
    """Interprétation des dates HTTP (RFC 2822)."""
    now = datetime.now(timezone.utc)
    future = now + timedelta(seconds=60)
    formatted = format_datetime(future)
    delay = retry_after_seconds(formatted)
    assert delay is not None
    assert 55.0 <= delay <= 65.0

    past = now - timedelta(seconds=60)
    past_formatted = format_datetime(past)
    assert retry_after_seconds(past_formatted) == 0.0


def test_retry_after_seconds_invalid() -> None:
    """Chaîne invalide ne provoquant pas de plantage."""
    assert retry_after_seconds("not-a-number-or-date") is None


def test_discord_rate_limited_error() -> None:
    """Instanciation de l'exception avec son retry_after."""
    err = DiscordRateLimitedError(12.5)
    assert err.retry_after == 12.5
    assert "12.5" in str(err)


def test_tiktok_state_parser() -> None:
    """Extraction du script JSON de réhydratation TikTok."""
    html = """
    <html>
      <head>
        <script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">{"status": "ok"}</script>
      </head>
      <body></body>
    </html>
    """
    parser = TikTokStateParser()
    parser.feed(html)
    assert parser.state_chunks == ['{"status": "ok"}']
