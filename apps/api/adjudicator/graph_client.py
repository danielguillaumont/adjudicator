"""A small, read-only Microsoft Graph client: GET only, paging, throttling.

- **GET only.** There is no method that sends anything but GET, so this
  client can't change a tenant.
- **Paging** follows ``@odata.nextLink``, but only to the Graph host it
  started on, so the bearer token is never sent anywhere else.
- **Throttling:** 429, 503 and 504 are retried, waiting for ``Retry-After``
  (capped), a few times before giving up with a clear error.
- **Errors** carry Graph's error code and message. The access token is never
  included in an error, a log line or a repr.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Final

import httpx

GRAPH_BASE: Final = "https://graph.microsoft.com/v1.0"
RETRY_STATUSES: Final = frozenset({429, 503, 504})
MAX_RETRIES: Final = 5
MAX_RETRY_AFTER_SECONDS: Final = 120.0
DEFAULT_TIMEOUT: Final = 60.0
MAX_PAGES: Final = 10_000


class GraphError(RuntimeError):
    """A Graph request that failed. ``status`` and ``code`` come from Graph."""

    def __init__(self, message: str, *, status: int, code: str = "", path: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.path = path

    @property
    def is_licence_problem(self) -> bool:
        text = f"{self.code} {self}".lower()
        return any(
            marker in text
            for marker in ("premium", "license", "licence", "aadpremiumlicenserequired")
        )


class GraphThrottled(GraphError):
    """Graph kept throttling after every retry."""


@dataclass(frozen=True)
class _Bearer:
    """Holds the token provider; its repr never shows a token."""

    provider: Callable[[], str]

    def __repr__(self) -> str:
        return "_Bearer(<hidden>)"


class GraphClient:
    def __init__(
        self,
        token_provider: Callable[[], str],
        *,
        base_url: str = GRAPH_BASE,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._bearer = _Bearer(token_provider)
        self._base = base_url.rstrip("/")
        self._host = httpx.URL(self._base).host
        self._sleep = sleep
        self._http = httpx.Client(transport=transport, timeout=timeout, follow_redirects=False)
        self.requests = 0

    def __enter__(self) -> GraphClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def __repr__(self) -> str:
        return f"GraphClient(base={self._base!r})"

    def url(self, path: str) -> str:
        return path if path.startswith("https://") else f"{self._base}/{path.lstrip('/')}"

    def get(self, path: str) -> dict[str, Any]:
        """GET one resource; retries throttling; raises GraphError on failure."""
        url = self.url(path)
        if httpx.URL(url).host != self._host:
            raise GraphError(
                f"Refusing to follow a link to another host ({httpx.URL(url).host}).",
                status=0,
                path=path,
            )
        attempt = 0
        while True:
            self.requests += 1
            response = self._http.get(
                url,
                headers={
                    "Authorization": f"Bearer {self._bearer.provider()}",
                    "Accept": "application/json",
                },
            )
            if response.status_code in RETRY_STATUSES and attempt < MAX_RETRIES:
                attempt += 1
                self._sleep(_retry_after(response, attempt))
                continue
            if response.status_code in RETRY_STATUSES:
                raise GraphThrottled(
                    f"Microsoft Graph is still throttling after {MAX_RETRIES} retries. "
                    "Try again later.",
                    status=response.status_code,
                    path=_short(url),
                )
            if response.status_code >= 400:
                code, message = _error_details(response)
                raise GraphError(
                    message or f"Graph returned HTTP {response.status_code}.",
                    status=response.status_code,
                    code=code,
                    path=_short(url),
                )
            try:
                body = response.json()
            except ValueError:
                raise GraphError(
                    "Graph returned something that isn't JSON.",
                    status=response.status_code,
                    path=_short(url),
                ) from None
            if not isinstance(body, dict):
                raise GraphError("Graph returned an unexpected shape.", status=response.status_code)
            return body

    def pages(self, path: str) -> Iterator[list[dict[str, Any]]]:
        """Each page's ``value``, following ``@odata.nextLink``."""
        next_url: str | None = path
        for _ in range(MAX_PAGES):
            if next_url is None:
                return
            body = self.get(next_url)
            value = body.get("value")
            yield (
                [item for item in value if isinstance(item, dict)]
                if isinstance(value, list)
                else []
            )
            link = body.get("@odata.nextLink")
            next_url = link if isinstance(link, str) and link else None
        raise GraphError(f"Stopped after {MAX_PAGES} pages of {_short(path)}.", status=0)

    def all(self, path: str) -> list[dict[str, Any]]:
        return [item for page in self.pages(path) for item in page]


def _retry_after(response: httpx.Response, attempt: int) -> float:
    header = response.headers.get("Retry-After", "")
    try:
        seconds = float(header)
    except ValueError:
        seconds = float(2**attempt)
    return max(0.0, min(seconds, MAX_RETRY_AFTER_SECONDS))


def _error_details(response: httpx.Response) -> tuple[str, str]:
    try:
        body = response.json()
    except ValueError:
        return "", ""
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return "", ""
    return str(error.get("code") or ""), str(error.get("message") or "")[:500]


def _short(url: str) -> str:
    """The path without the query string, for messages."""
    parsed = httpx.URL(url)
    return parsed.path
