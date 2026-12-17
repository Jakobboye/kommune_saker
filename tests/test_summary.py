import httpx
import pytest
from openai import AsyncOpenAI

from app.summary import LocalModel, MeetingSummary, SummaryService


class FakeModel:
    model = "test-model"

    async def json_response(self, _system: str, _user: str):
        return {
            "overview": ["Møtet har en sak om drift."],
            "priority_cases": ["Saken har økonomiske følger."],
            "cases": [
                {
                    "case_id": 100,
                    "case_number": "PS 1/2027",
                    "title": "Drift",
                    "summary": "Administrasjonen foreslår å fortsette driften.",
                    "proposed_decision": "Fortsett driften.",
                    "economic_consequences": "Koster 1 million kroner.",
                    "change_since_previous": None,
                    "importance": "Budsjettsaken påvirker neste år.",
                    "citations": [
                        {
                            "document_id": 200,
                            "title": "Saksframlegg",
                            "page": 3,
                            "url": "/Documents/ShowDocument/db/1/200",
                        }
                    ],
                    "uncertainty": None,
                }
            ],
            "warnings": [],
        }


class NeverCalledElements:
    async def get_case(self, _case_id: int):
        raise AssertionError("Testen skal ikke hente fra portalen")


@pytest.mark.asyncio
async def test_local_model_reports_ollama_server_error(caplog):
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            json={"error": "runner connection closed"},
            request=request,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http_client:
        async with AsyncOpenAI(
            api_key="ollama",
            base_url="http://localhost:11434/v1",
            http_client=http_client,
            max_retries=0,
        ) as client:
            model = LocalModel(
                base_url="http://localhost:11434/v1", model="test", client=client
            )
            with pytest.raises(ValueError, match="Ollama fikk en intern feil"):
                await model.json_response("system", "prompt")

    assert "runner connection closed" in caplog.text


def test_meeting_summary_requires_structured_citations():
    with pytest.raises(ValueError):
        MeetingSummary.model_validate({"overview": ["Tekst"], "cases": []})


def test_summary_rejects_document_not_present_in_context():
    summary = MeetingSummary.model_validate(
        {
            "overview": ["Møtet har en sak om drift."],
            "priority_cases": [],
            "cases": [
                {
                    "case_id": 100,
                    "title": "Drift",
                    "summary": "Administrasjonen foreslår å fortsette driften.",
                    "citations": [
                        {
                            "document_id": 999,
                            "title": "Fantomsak",
                            "url": "https://invalid.example",
                        }
                    ],
                }
            ],
        }
    )


def test_missing_model_citation_is_filled_from_case_context():
    response = {
    "overview": ["Møtet har en metadata-sak."],
    "cases": [
        {
            "case_id": 100,
            "title": "Referatsaker",
            "summary": "Saken er oppført på saksliste.",
            "citations": [],
        }
    ],
    }
    cases = [
    {
        "case_id": 100,
        "documents": [
            {
                "document_id": 0,
                "title": "Elements – saksliste og møteinformasjon",
                "page": None,
                "url": "https://elements.example/DmbMeeting/1",
            }
        ],
    }
    ]

    repaired = SummaryService._fill_missing_citations(response, cases)
    summary = MeetingSummary.model_validate(repaired)

    assert summary.cases[0].citations[0].document_id == 0
    assert "Ingen publisert dokumenttekst" in (
    summary.cases[0].uncertainty or ""
    )
    SummaryService._validate_summary_sources(summary, cases)

    with pytest.raises(ValueError, match="kildehenvisning"):
        SummaryService._validate_summary_sources(
            summary,
            [
                {
                    "case_id": 100,
                    "documents": [
                        {
                            "document_id": 200,
                            "title": "Saksframlegg",
                            "page": None,
                            "url": "https://valid.example",
                        }
                    ],
                }
            ],
        )


@pytest.mark.asyncio
async def test_agent_answers_only_after_summary_exists(database, settings):
    meeting = {
        "Id": 1,
        "MeetingNumber": 1,
        "DmbId": 8,
        "MeetingRoom": "Rådhuset",
        "StartDate": "2027-02-03T17:15:00+01:00",
        "EndDate": "2027-02-03T21:00:00+01:00",
        "Database": "db",
    }
    list_record = {
        "MO_ID": 1,
        "MO_START": "2027-02-03T17:15:00",
        "MO_SLUTT": "2027-02-03T21:00:00",
        "MO_ROM": "Rådhuset",
        "UT_ID": 8,
        "Database": "db",
    }
    now = "2026-12-16T21:00:00+01:00"
    database.upsert_board(8, "Kommunestyret", "KST", now)
    database.upsert_meeting(meeting, list_record, "hash", now)
    database.commit()
    service = SummaryService(
        database,
        NeverCalledElements(),
        settings,
        model=FakeModel(),
    )

    with pytest.raises(ValueError, match="Generer et sammendrag"):
        await service.answer("Hva er viktig?", 1)


def test_meeting_protocol_can_support_a_case_summary():
    response = {
        "overview": ["Vedtaket fremgår av møteprotokollen."],
        "cases": [
            {
                "case_id": 100,
                "title": "Vedtak",
                "summary": "Saken ble vedtatt i møtet.",
                "citations": [],
            }
        ],
    }
    cases = [{"case_id": 100, "documents": []}]
    meeting_documents = [
        {
            "document_id": 601,
            "title": "Møteprotokoll",
            "page": 4,
            "url": "https://elements.example/meeting-protocol/601",
            "text": "PS 1 ble vedtatt.",
        }
    ]

    repaired = SummaryService._fill_missing_citations(
        response, cases, meeting_documents
    )
    summary = MeetingSummary.model_validate(repaired)

    assert summary.cases[0].citations[0].document_id == 601
    SummaryService._validate_summary_sources(
        summary, cases, meeting_documents
    )


def test_inexact_model_citation_is_normalized_to_trusted_source():
    response = {
        "overview": ["Møtet har et vedtak."],
        "cases": [
            {
                "case_id": 100,
                "title": "Vedtak",
                "summary": "Saken ble vedtatt.",
                "citations": [
                    {
                        "document_id": 601,
                        "title": "Moteprotokoll.pdf",
                        "page": 99,
                        "url": "https://wrong.example/protocol",
                    }
                ],
            }
        ],
    }
    cases = [{"case_id": 100, "documents": []}]
    meeting_documents = [
        {
            "document_id": 601,
            "title": "Møteprotokoll",
            "page": 4,
            "url": "https://elements.example/meeting-protocol/601",
            "text": "PS 1 ble vedtatt.",
        }
    ]

    canonical = SummaryService._canonicalize_citations(
        response, cases, meeting_documents
    )
    summary = MeetingSummary.model_validate(canonical)

    assert summary.cases[0].citations[0].title == "Møteprotokoll"
    assert summary.cases[0].citations[0].page == 4
    assert summary.cases[0].citations[0].url.endswith("/601")
    assert "normalisert" in (summary.cases[0].uncertainty or "")


class SchemaIgnoringThenValidModel:
    model = "test-model"

    def __init__(self) -> None:
        self.calls = 0

    async def json_response(self, _system: str, _user: str):
        self.calls += 1
        if self.calls == 1:
            return {"summary": "The meeting covered infrastructure."}
        return await FakeModel().json_response(_system, _user)


@pytest.mark.asyncio
async def test_summary_retries_once_when_model_ignores_schema(
    database, settings, monkeypatch
):
    now = "2026-12-16T21:00:00+01:00"
    database.upsert_board(8, "Kommunestyret", "KST", now)
    database.upsert_meeting(
        {
            "Id": 1,
            "DmbId": 8,
            "StartDate": "2027-02-03T17:15:00+01:00",
            "Database": "db",
        },
        {"MO_ID": 1, "UT_ID": 8},
        "hash",
        now,
    )
    database.replace_cases(1, [{"Id": 100, "Title": "Drift"}], now)
    database.save_document(
        document_id=200,
        case_id=100,
        meeting_id=1,
        title="Saksframlegg",
        document_type="SF",
        mime_type="text/plain",
        is_main=True,
        source_url="/Documents/ShowDocument/db/1/200",
        content_hash="doc-hash",
        chunks=[(0, 1, 1, "Administrasjonen foreslår å fortsette driften.")],
        now=now,
    )
    database.commit()

    async def skip_download(*_args, **_kwargs):
        return None

    monkeypatch.setattr(SummaryService, "_prepare_documents", skip_download)
    model = SchemaIgnoringThenValidModel()
    service = SummaryService(
        database, NeverCalledElements(), settings, model=model
    )

    result = await service.analyze_meeting(1)

    assert model.calls == 2
    assert result["summary"]["cases"][0]["case_id"] == 100
