import asyncio
import time
from typing import Any

import httpx


class ElementsContractError(RuntimeError):
    pass


class ElementsClient:
    def __init__(
        self,
        base_url: str,
        tenant: str,
        user_agent: str,
        request_delay_seconds: float = 1.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._request_delay_seconds = max(0.0, request_delay_seconds)
        self._headers = {
            "tenant": tenant,
            "Accept": "application/json",
            "User-Agent": user_agent,
        }
        self._client = client or httpx.AsyncClient(
            base_url=self._base_url,
            headers=self._headers,
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False,
        )
        self._owns_client = client is None
        self._last_request_started_at = 0.0

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> "ElementsClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def get_year_meetings(self, year: int) -> list[dict[str, Any]]:
        payload = await self._get_json(
            f"/api/PredefinedQuery/DmbMeetings?year={year}"
        )
        if not isinstance(payload, list):
            raise ElementsContractError("Møtelisten ble ikke returnert som en liste")
        return payload

    async def get_meeting(self, meeting_id: int) -> dict[str, Any]:
        payload = await self._get_json(f"/api/Meetings/{meeting_id}")
        if not isinstance(payload, dict):
            raise ElementsContractError("Møtet ble ikke returnert som et objekt")
        return payload

    async def get_agenda(self, meeting_id: int) -> list[dict[str, Any]]:
        payload = await self._get_json(
            f"/api/DmbHandlings/GetByMeetingId/{meeting_id}"
        )
        if not isinstance(payload, list):
            raise ElementsContractError("Sakslisten ble ikke returnert som en liste")
        return payload

    async def get_case(self, case_id: int) -> dict[str, Any]:
        payload = await self._get_json(f"/api/DmbHandlings/{case_id}")
        if not isinstance(payload, dict):
            raise ElementsContractError("Saken ble ikke returnert som et objekt")
        return payload

    async def get_bytes(
        self, relative_url: str
    ) -> tuple[bytes, str, str | None]:
        response = await self._get(relative_url)
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("text/html"):
            raise ElementsContractError(
                f"Dokumentadressen returnerte HTML i stedet for et dokument: {relative_url}"
            )
        return (
            response.content,
            content_type,
            response.headers.get("content-disposition"),
        )

    async def _get_json(self, relative_url: str) -> Any:
        response = await self._get(relative_url)
        content_type = response.headers.get("content-type", "")
        if "application/json" not in content_type:
            content_description = "HTML" if "text/html" in content_type else (
                content_type or "ukjent innholdstype"
            )
            raise ElementsContractError(
                f"Elements returnerte {content_description} "
                f"i stedet for JSON: {relative_url}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ElementsContractError(
                f"Elements returnerte ugyldig JSON: {relative_url}"
            ) from exc

    async def _get(self, relative_url: str) -> httpx.Response:
        await self._wait_for_rate_limit()
        response = await self._client.get(relative_url, headers=self._headers)
        response.raise_for_status()
        return response

    async def _wait_for_rate_limit(self) -> None:
        if not self._request_delay_seconds:
            return
        elapsed = time.monotonic() - self._last_request_started_at
        remaining = self._request_delay_seconds - elapsed
        if remaining > 0:
            await asyncio.sleep(remaining)
        self._last_request_started_at = time.monotonic()


def create_client_from_settings(settings: object) -> ElementsClient:
    return ElementsClient(
        base_url=getattr(settings, "elements_base_url"),
        tenant=getattr(settings, "elements_tenant"),
        user_agent=getattr(settings, "user_agent"),
        request_delay_seconds=getattr(settings, "request_delay_seconds"),
    )

