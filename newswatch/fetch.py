"""Bounded HTTP reads for the polling sources.

Every fetch has a timeout and a byte cap, goes only to a host the caller listed,
never follows a redirect and never puts a header value in an error message.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

USER_AGENT = "ai-trader-newswatch/0.1"
MAX_BODY_BYTES = 2_000_000
TIMEOUT_S = 20.0


class FetchError(Exception):
    """A fetch failed; the message names the host and status, nothing else."""


@dataclass(frozen=True)
class Fetched:
    status: int
    body: bytes
    etag: str | None = None
    last_modified: str | None = None

    @property
    def not_modified(self) -> bool:
        return self.status == 304


class Fetcher(Protocol):
    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | list[str]] | None = None,
        headers: Mapping[str, str] | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> Fetched:
        """GET ``url``; 304 comes back as a result, any other non-200 raises."""
        ...


def user_agent(contact: str | None) -> str:
    return f"{USER_AGENT} ({contact})" if contact else USER_AGENT


class HttpFetcher:
    def __init__(
        self,
        client: httpx.AsyncClient,
        allowed_hosts: frozenset[str],
        *,
        contact: str | None = None,
        max_bytes: int = MAX_BODY_BYTES,
        timeout_s: float = TIMEOUT_S,
    ) -> None:
        self._client = client
        self._allowed = allowed_hosts
        self._agent = user_agent(contact)
        self._max_bytes = max_bytes
        self._timeout_s = timeout_s

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | list[str]] | None = None,
        headers: Mapping[str, str] | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> Fetched:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or host not in self._allowed:
            raise FetchError(f"refused: {host or 'no host'} is not an allowed host")
        sent = {"User-Agent": self._agent, "Accept-Encoding": "gzip", **(headers or {})}
        if etag:
            sent["If-None-Match"] = etag
        if last_modified:
            sent["If-Modified-Since"] = last_modified
        try:
            async with self._client.stream(
                "GET",
                url,
                params=params,
                headers=sent,
                timeout=self._timeout_s,
                follow_redirects=False,
            ) as response:
                if response.status_code == 304:
                    return Fetched(304, b"", etag, last_modified)
                if response.status_code != 200:
                    raise FetchError(f"{host} answered {response.status_code}")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > self._max_bytes:
                        raise FetchError(f"{host} answer is over the size cap")
                return Fetched(
                    200,
                    bytes(body),
                    response.headers.get("etag"),
                    response.headers.get("last-modified"),
                )
        except httpx.HTTPError as error:
            raise FetchError(
                f"{host} request failed: {type(error).__name__}"
            ) from error
