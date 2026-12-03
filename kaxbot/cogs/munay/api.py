"""Async client for the Munay internal REST contract (``/internal/v1``).

The Worker ``kax-admin-v2`` (``api.sejamunay.com.br``) authenticates every call
with a bearer token from its ``KAX_INTERNAL_TOKENS`` map (scopes ``bot`` and,
for :meth:`MunayAPI.rekey`, ``licenses:write``) and an
``X-Actor`` header; every mutation carries an ``Idempotency-Key`` that is reused
across retries so the Worker answers a replay without applying it twice.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Dict, List, Mapping, Optional

import aiohttp

log = logging.getLogger("kaxbot.munay.api")

DEFAULT_BASE_URL = "https://api.sejamunay.com.br/internal/v1"
_RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
_ATTEMPTS = 3


class MunayAPIError(Exception):
    """A failed call to the internal API.

    Attributes
    ----------
    status : int or None
        HTTP status, or ``None`` for network errors.
    code : str or None
        The Worker's machine-readable ``error`` code (e.g. ``customer_not_found``).
    """

    def __init__(self, message: str, *, status: Optional[int] = None, code: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.code = code

    @property
    def not_found(self) -> bool:
        return self.status == 404


class MunayAPI:
    """Thin, retrying client for ``/internal/v1``.

    Parameters
    ----------
    session : aiohttp.ClientSession
        Shared session owned by the cog.
    base_url : str
        Base URL ending in ``/internal/v1``.
    token : str
        Internal service token with the ``bot`` scope.
    actor : str
        Default ``X-Actor`` value; per-call actors override it.
    """

    def __init__(
        self, session: aiohttp.ClientSession, base_url: str, token: str, *, actor: str
    ) -> None:
        self._session = session
        self._base = base_url.rstrip("/")
        self._token = token
        self._actor = actor

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        body: Optional[Mapping[str, Any]] = None,
        actor: Optional[str] = None,
        timeout: float = 20.0,
    ) -> Dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "X-Actor": actor or self._actor,
            "Accept": "application/json",
        }
        if method != "GET":
            headers["Idempotency-Key"] = str(uuid.uuid4())
        url = f"{self._base}{path}"
        client_timeout = aiohttp.ClientTimeout(total=timeout)
        last: Optional[MunayAPIError] = None
        for attempt in range(_ATTEMPTS):
            try:
                async with self._session.request(
                    method, url, params=params, json=body, headers=headers, timeout=client_timeout
                ) as resp:
                    payload = await resp.json(content_type=None)
                    if resp.status < 400:
                        return payload if isinstance(payload, dict) else {}
                    error = payload if isinstance(payload, dict) else {}
                    last = MunayAPIError(
                        str(error.get("message") or error.get("detail") or resp.reason),
                        status=resp.status,
                        code=error.get("error") or error.get("code"),
                    )
                    if resp.status not in _RETRY_STATUSES:
                        raise last
                    retry_after = resp.headers.get("Retry-After")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                last = MunayAPIError(f"{type(exc).__name__}: {exc}")
                retry_after = None
            if attempt + 1 < _ATTEMPTS:
                delay = (
                    float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
                )
                await asyncio.sleep(min(delay, 30.0))
        assert last is not None
        raise last

    # ------------------------------------------------------------------ events

    async def events(self, after: int, *, wait: int = 25, limit: int = 100) -> Dict[str, Any]:
        """Long-poll the outbox: ``{"events": [...], "next_cursor": int}``."""
        return await self._request(
            "GET",
            "/events",
            params={"after": after, "wait": wait, "limit": limit},
            timeout=wait + 20.0,
        )

    async def get_cursor(self, consumer: str) -> Optional[int]:
        try:
            data = await self._request("GET", f"/consumers/{consumer}/cursor")
        except MunayAPIError as exc:
            if exc.not_found:
                return None
            raise
        return int(data["cursor"])

    async def put_cursor(self, consumer: str, cursor: int) -> None:
        await self._request("PUT", f"/consumers/{consumer}/cursor", body={"cursor": str(cursor)})

    # --------------------------------------------------------------- customers

    async def licenses(self, discord_id: int) -> List[Dict[str, Any]]:
        """Licenses of the customer linked to ``discord_id`` (empty when not linked)."""
        try:
            data = await self._request("GET", "/licenses", params={"discord_id": str(discord_id)})
        except MunayAPIError as exc:
            if exc.not_found:
                return []
            raise
        return list(data.get("licenses") or [])

    async def entitlement(self, discord_id: int) -> Optional[str]:
        """Highest active tier name (``TRIAL``/``VIP``/``MASTER``) or ``None``."""
        try:
            data = await self._request("GET", f"/discord/entitlements/{discord_id}")
        except MunayAPIError as exc:
            if exc.not_found:
                return None
            raise
        return data.get("tier")

    async def entitlements(self, after: str = "0", limit: int = 200) -> Dict[str, Any]:
        """Page of ``{"items": [{discord_id, tier}], "next": str | None}``."""
        return await self._request(
            "GET", "/discord/entitlements", params={"after": after, "limit": limit}
        )

    async def portal_link(self, discord_id: int, locale: str = "pt") -> str:
        """One-shot (15 min) portal URL that links the Discord account and shows the keys."""
        data = await self._request(
            "POST",
            "/discord/link",
            body={"discord_id": str(discord_id), "locale": locale},
            actor=f"discord:{discord_id}",
        )
        return str(data["url"])

    async def escalate(
        self, discord_id: int, reason: str, *, channel: str = "discord-ticket"
    ) -> str:
        data = await self._request(
            "POST",
            "/support/escalations",
            body={"discord_id": str(discord_id), "reason": reason[:500], "channel": channel},
            actor=f"discord:{discord_id}",
        )
        return str(data["ticket_id"])

    async def rekey(self, license_id: int, *, actor: str) -> Dict[str, Any]:
        """Rotate a license key; returns ``{"key": "KAX2-...", "license": {...}}``."""
        return await self._request("POST", f"/licenses/{int(license_id)}/rekey", actor=actor)
