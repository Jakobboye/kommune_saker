from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.sync import SyncService


class FakeElements:
    def __init__(self) -> None:
        self.meeting_ids: list[int] = []
        self.agenda_ids: list[int] = []

    async def get_year_meetings(self, year: int):
        if year == 2026:
            return [
                {
                    "MO_ID": 4,
                    "MO_START": "2026-12-09T17:15:00",
                    "MO_SLUTT": "2026-12-09T19:50:00",
                    "MO_STED": None,
                    "MO_ROM": "Rådhuset",
                    "UT_ID": 8,
                    "UT_NAVN": "Kommunestyret",
                    "Database": "db-id",
                },
                {
                    "MO_ID": 5,
                    "MO_START": "2026-10-01T17:15:00",
                    "MO_SLUTT": "2026-10-01T19:50:00",
                    "MO_STED": None,
                    "MO_ROM": "Rådhuset",
                    "UT_ID": 8,
                    "UT_NAVN": "Kommunestyret",
                    "Database": "db-id",
                },
            ]
        assert year == 2027
        return [
            {
                "MO_ID": 1,
                "MO_START": "2027-02-03T17:15:00",
                "MO_SLUTT": "2027-02-03T21:00:00",
                "MO_STED": None,
                "MO_ROM": "Rådhuset",
                "UT_ID": 8,
                "UT_NAVN": "Kommunestyret",
                "Database": "db-id",
            },
            {
                "MO_ID": 2,
                "MO_START": "2026-01-01T17:15:00",
                "MO_SLUTT": "2026-01-01T21:00:00",
                "MO_STED": None,
                "MO_ROM": "Rådhuset",
                "UT_ID": 8,
                "UT_NAVN": "Kommunestyret",
                "Database": "db-id",
            },
            {
                "MO_ID": 3,
                "MO_START": "2027-02-04T17:15:00",
                "UT_ID": 99,
                "UT_NAVN": "Annet utvalg",
                "Database": "db-id",
            },
        ]

    async def get_meeting(self, meeting_id: int):
        self.meeting_ids.append(meeting_id)
        return {
            "Id": meeting_id,
            "MeetingNumber": meeting_id,
            "MeetingLocation": None,
            "MeetingRoom": "Rådhuset",
            "DmbId": 8,
            "StartDate": "2027-02-03T17:15:00+01:00",
            "EndDate": "2027-02-03T21:00:00+01:00",
            "Database": "db-id",
        }

    async def get_agenda(self, meeting_id: int):
        self.agenda_ids.append(meeting_id)
        return [
            {
                "Id": meeting_id * 100,
                "MeetingId": meeting_id,
                "Title": "En offentlig sak",
                "MeetingCaseTypeId": "PS",
                "SequenceNumber": 1,
                "Year": 2027,
                "ProtocolPublished": False,
                "ProtocolRestricted": False,
                "SortOrder": 1,
            }
        ]


def test_oslo_timezone_is_available():
    oslo = ZoneInfo("Europe/Oslo")

    assert oslo.key == "Europe/Oslo"


@pytest.mark.asyncio
async def test_sync_only_imports_future_selected_meetings(database, settings):
    fake = FakeElements()
    service = SyncService(
        database,
        fake,
        settings,
        now=datetime(2026, 12, 16, tzinfo=ZoneInfo("Europe/Oslo")),
    )

    result = await service.sync_year(2027, board_ids=[8])

    assert result["imported"] == 1
    assert result["updated"] == 0
    assert result["skipped"] == 2
    assert fake.meeting_ids == [1]
    assert database.get_meeting(1)["board_name"] == "Kommunestyret"
    assert database.get_cases(1)[0]["case_number"] == "PS 1/2027"


@pytest.mark.asyncio
async def test_sync_refreshes_an_already_imported_past_meeting(database, settings):
    fake = FakeElements()
    settings_now = datetime(2026, 12, 16, tzinfo=ZoneInfo("Europe/Oslo"))
    service = SyncService(database, fake, settings, now=settings_now)
    await service.sync_year(2027, board_ids=[8])
    later = SyncService(
        database,
        fake,
        settings,
        now=datetime(2027, 3, 1, tzinfo=ZoneInfo("Europe/Oslo")),
    )

    result = await later.sync_year(2027, board_ids=[8])

    assert result["updated"] == 1
    assert fake.meeting_ids == [1, 1]


def test_published_meeting_protocol_marks_cases_as_published(database):
    now = "2026-12-17T10:00:00+01:00"
    database.upsert_board(8, "Kommunestyret", "KST", now)
    database.upsert_meeting(
        {
            "Id": 96,
            "DmbId": 8,
            "MeetingNumber": 9,
            "StartDate": "2026-12-09T17:15:00+01:00",
            "EndDate": "2026-12-09T19:50:00+01:00",
            "Database": "db-id",
            "MeetingDocuments": [
                {
                    "Id": 622,
                    "DmbDocumentTypeId": "MP",
                    "IsRestricted": False,
                }
            ],
        },
        {"MO_ID": 96, "UT_ID": 8},
        "meeting-hash",
        now,
    )
    database.replace_cases(
        96,
        [
            {
                "Id": 981,
                "Title": "Rapportering 3. kvartal 2026",
                "ProtocolPublished": False,
                "ProtocolRestricted": False,
            }
        ],
        now,
    )
    database.commit()

    case = database.get_cases(96)[0]

    assert case["protocol_published"] == 1


def test_app_settings_are_persisted(database):
    database.set_setting("ai.provider", "ollama")
    database.set_setting("ai.ollama_model", "qwen3:14b")
    database.commit()

    assert database.get_setting("ai.provider") == "ollama"
    assert database.get_setting("ai.ollama_model") == "qwen3:14b"


@pytest.mark.asyncio
async def test_removed_case_is_recorded_as_a_change(database, settings):
    fake = FakeElements()
    service = SyncService(
        database,
        fake,
        settings,
        now=datetime(2026, 12, 16, tzinfo=ZoneInfo("Europe/Oslo")),
    )
    await service.sync_year(2027, board_ids=[8])
    case_id = database.get_cases(1)[0]["id"]
    database.replace_cases(1, [], "2026-12-17T10:00:00+01:00")
    database.commit()

    assert database.get_cases(1) == []
    assert any(
        change["entity_id"] == case_id
        and change["field_name"] == "removed_from_meeting"
        for change in database.get_changes(1)
    )


@pytest.mark.asyncio
async def test_sync_imports_completed_meetings_from_last_30_days(
    database, settings
):
    fake = FakeElements()
    service = SyncService(
        database,
        fake,
        settings,
        now=datetime(2026, 12, 16, tzinfo=ZoneInfo("Europe/Oslo")),
    )

    result = await service.sync_year(2026, board_ids=[8])

    assert result["imported"] == 1
    assert result["skipped"] == 1
    assert fake.meeting_ids == [4]
    assert database.get_meeting(4) is not None
