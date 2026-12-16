import hashlib
import json
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .config import Settings
from .db import Database
from .elements import ElementsClient


class SyncService:
    def __init__(
        self,
        database: Database,
        client: ElementsClient,
        settings: Settings,
        now: datetime | None = None,
    ) -> None:
        self._database = database
        self._client = client
        self._settings = settings
        self._now = now or datetime.now(ZoneInfo(settings.app_timezone))

    async def sync_year(
        self, year: int, board_ids: list[int] | None = None
    ) -> dict[str, Any]:
        started_at = self._now.isoformat()
        sync_id = self._database.begin_sync(year, started_at)
        selected = set(board_ids) if board_ids else None
        recent_cutoff = self._now - timedelta(
            days=self._settings.history_days
        )
        imported = 0
        updated = 0
        skipped = 0
        try:
            meetings = await self._client.get_year_meetings(year)
            for list_record in meetings:
                source_board_id = self._require_int(list_record, "UT_ID")
                if selected is not None and source_board_id not in selected:
                    skipped += 1
                    continue

                meeting_id = self._require_int(list_record, "MO_ID")
                start_at = self._parse_source_datetime(
                    self._require_text(list_record, "MO_START")
                )
                was_stored = self._database.has_meeting(meeting_id)
                if start_at < recent_cutoff and not was_stored:
                    skipped += 1
                    continue

                board = self._board_from_list_record(list_record)
                self._database.upsert_board(
                    board["id"], board["name"], board.get("short_code"), started_at
                )
                meeting = await self._client.get_meeting(meeting_id)
                agenda = await self._client.get_agenda(meeting_id)
                content_hash = self._content_hash(meeting, agenda)
                self._database.upsert_meeting(
                    meeting, list_record, content_hash, started_at
                )
                self._database.replace_cases(meeting_id, agenda, started_at)
                self._database.commit()
                if was_stored:
                    updated += 1
                else:
                    imported += 1
        except Exception as exc:
            self._database.rollback()
            self._database.finish_sync(
                sync_id, datetime.now(ZoneInfo(self._settings.app_timezone)).isoformat(),
                "failed",
                f"{type(exc).__name__}: {exc}",
            )
            raise

        completed_at = datetime.now(ZoneInfo(self._settings.app_timezone)).isoformat()
        self._database.finish_sync(sync_id, completed_at, "completed", None)
        return {
            "year": year,
            "imported": imported,
            "updated": updated,
            "skipped": skipped,
            "completed_at": completed_at,
        }

    @staticmethod
    def _require_int(record: dict[str, Any], key: str) -> int:
        value = record.get(key)
        if value is None:
            raise ValueError(f"Elements-møtet mangler {key}")
        return int(value)

    @staticmethod
    def _require_text(record: dict[str, Any], key: str) -> str:
        value = record.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError(f"Elements-møtet mangler tekstfeltet {key}")
        return value

    @staticmethod
    def _parse_source_datetime(value: str) -> datetime:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=ZoneInfo("Europe/Oslo"))
        return parsed

    @staticmethod
    def _board_from_list_record(record: dict[str, Any]) -> dict[str, Any]:
        name = record.get("UT_NAVN")
        if not isinstance(name, str) or not name:
            raise ValueError("Elements-møtet mangler UT_NAVN")
        return {
            "id": int(record["UT_ID"]),
            "name": name,
            "short_code": None,
        }

    @staticmethod
    def _content_hash(
        meeting: dict[str, Any], agenda: list[dict[str, Any]]
    ) -> str:
        payload = json.dumps(
            {"meeting": meeting, "agenda": agenda},
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

