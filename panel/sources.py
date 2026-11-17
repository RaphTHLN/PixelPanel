"""Récupération des données publiques Discord et TikTok."""

import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

import requests

from panel.config import DISCORD_URL, TIKTOK_URL, TIKTOK_USERNAME


class DiscordRateLimitedError(Exception):
    """Rate limit Discord en respectant son délai Retry-After."""

    def __init__(self, retry_after: float | None) -> None:
        self.retry_after = retry_after
        super().__init__(f"limite de débit Discord (Retry-After={retry_after})")


def retry_after_seconds(value: str | None) -> float | None:
    """Interprète Retry-After, fourni en secondes ou sous forme de date HTTP."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def fetch_member_count() -> tuple[int, int | None]:
    """Récupère les compteurs publics; aucune authentification n'est utilisée."""
    response = requests.get(DISCORD_URL, timeout=10)
    if response.status_code == 429:
        wait = retry_after_seconds(response.headers.get("Retry-After"))
        raise DiscordRateLimitedError(wait)
    response.raise_for_status()

    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("réponse Discord JSON invalide")
    members = data.get("approximate_member_count")
    presences = data.get("approximate_presence_count")
    if not isinstance(members, int) or isinstance(members, bool) or members < 0:
        raise ValueError("réponse Discord sans approximate_member_count valide")
    if not isinstance(presences, int) or isinstance(presences, bool):
        presences = None
    return members, presences


class TikTokStateParser(HTMLParser):
    """Extrait l’état JSON intégré à la page publique TikTok."""

    def __init__(self) -> None:
        super().__init__()
        self._reading_state = False
        self.state_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("id") == "__UNIVERSAL_DATA_FOR_REHYDRATION__":
            self._reading_state = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._reading_state:
            self._reading_state = False

    def handle_data(self, data: str) -> None:
        if self._reading_state:
            self.state_chunks.append(data)


def fetch_tiktok_follower_count() -> int:
    """Lit le compteur public TikTok intégré à la page du profil."""
    response = requests.get(
        TIKTOK_URL,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=15,
    )
    response.raise_for_status()

    parser = TikTokStateParser()
    parser.feed(response.text)
    if not parser.state_chunks:
        raise ValueError("état public TikTok absent de la page")

    state = json.loads("".join(parser.state_chunks))
    if not isinstance(state, dict):
        raise ValueError("état public TikTok invalide")
    default_scope = state.get("__DEFAULT_SCOPE__")
    user_detail = (
        default_scope.get("webapp.user-detail")
        if isinstance(default_scope, dict)
        else None
    )
    user_info = user_detail.get("userInfo") if isinstance(user_detail, dict) else None
    if not isinstance(user_info, dict):
        raise ValueError("informations du profil TikTok absentes")

    profile_user = user_info.get("user")
    username = (
        profile_user.get("uniqueId") if isinstance(profile_user, dict) else None
    )
    if (
        not isinstance(username, str)
        or username.casefold() != TIKTOK_USERNAME.casefold()
    ):
        raise ValueError(f"profil TikTok inattendu : @{username}")

    stats = user_info.get("statsV2")
    follower_count = stats.get("followerCount") if isinstance(stats, dict) else None
    if isinstance(follower_count, bool):
        raise ValueError("compteur d’abonnés TikTok invalide")
    try:
        count = int(follower_count)
    except (TypeError, ValueError) as error:
        raise ValueError("compteur d’abonnés TikTok absent ou invalide") from error
    if count < 0:
        raise ValueError("compteur d’abonnés TikTok négatif")
    return count
