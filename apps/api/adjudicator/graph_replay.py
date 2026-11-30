"""Replay recorded Microsoft Graph responses (fictional fixtures, demo seeding).

A recording maps each request URL the collector makes to the status and body
Graph returned. Replaying it through ``httpx.MockTransport`` runs the real
collector, paging and all, without a network or a tenant.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import httpx

RECORDING_SCHEMA: Final = "adjudicator.graph-recording.v1"


def url_key(url: str | httpx.URL) -> str:
    """One spelling per URL, whatever the client escaped."""
    parsed = httpx.URL(str(url))
    from urllib.parse import unquote

    return unquote(f"{parsed.path}?{parsed.query.decode()}" if parsed.query else parsed.path)


def load_recording(path: Path) -> dict[str, Any]:
    recording = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(recording, dict) or recording.get("schema") != RECORDING_SCHEMA:
        raise ValueError(f"{path.name} isn't a Graph recording ({RECORDING_SCHEMA}).")
    return recording


def replay_transport(
    recording: dict[str, Any], *, misses: list[str] | None = None
) -> httpx.MockTransport:
    """Answer recorded URLs; anything else is a 404 and is noted in ``misses``."""
    responses = {url_key(k): v for k, v in recording["responses"].items()}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            return httpx.Response(405, json={"error": {"code": "MethodNotAllowed"}})
        entry = responses.get(url_key(request.url))
        if entry is None:
            if misses is not None:
                misses.append(url_key(request.url))
            return httpx.Response(
                404,
                json={"error": {"code": "Request_ResourceNotFound", "message": "Not recorded."}},
            )
        return httpx.Response(int(entry["status"]), json=entry["body"])

    return httpx.MockTransport(handler)


def recording_transport(
    inner: Callable[[httpx.Request], httpx.Response], into: dict[str, Any]
) -> httpx.MockTransport:
    """Wrap a handler and record every response it gives (fixture generation)."""

    def handler(request: httpx.Request) -> httpx.Response:
        response = inner(request)
        into[url_key(request.url)] = {"status": response.status_code, "body": response.json()}
        return response

    return httpx.MockTransport(handler)
