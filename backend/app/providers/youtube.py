"""YouTube Data API, used only by the weekly catalog refresh (never during an analysis).

Quota: search.list has its own bucket of 100 calls/day; playlists.list costs 1 unit per
call of up to 50 ids from the separate 10,000-unit pool.
"""
import logging

import requests

from ..config import get_settings

log = logging.getLogger(__name__)
API = "https://www.googleapis.com/youtube/v3/"


def _get(endpoint: str, **params) -> dict:
    key = get_settings().youtube_api_key
    if not key:
        raise RuntimeError("no YOUTUBE_API_KEY set")
    try:
        r = requests.get(API + endpoint, params={**params, "key": key}, timeout=15)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        # never log or chain e itself: requests puts the URL, and so key=, in the message
        status = getattr(getattr(e, "response", None), "status_code", None)
        log.error("YouTube %s failed: %s (HTTP %s)", endpoint, type(e).__name__, status)
        raise RuntimeError(f"YouTube {endpoint} failed (HTTP {status})") from None


def search_playlists(query: str, max_results: int = 5) -> list[dict]:
    """[{id, title, channel, description}] for playlists matching query (1 search.list call)."""
    data = _get("search", part="snippet", q=query, type="playlist", maxResults=max_results)
    return [{"id": i["id"]["playlistId"], "title": i["snippet"]["title"],
             "channel": i["snippet"]["channelTitle"], "description": i["snippet"].get("description", "")}
            for i in data.get("items", []) if i.get("id", {}).get("playlistId")]


def playlist_details(ids: list[str]) -> dict[str, dict]:
    """{id: {title, channel, items}} for the playlists that still exist."""
    out = {}
    for k in range(0, len(ids), 50):
        data = _get("playlists", part="snippet,contentDetails", id=",".join(ids[k:k + 50]), maxResults=50)
        for i in data.get("items", []):
            out[i["id"]] = {"title": i["snippet"]["title"], "channel": i["snippet"]["channelTitle"],
                            "items": i["contentDetails"]["itemCount"]}
    return out
