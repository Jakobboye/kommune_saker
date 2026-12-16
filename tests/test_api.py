from fastapi.testclient import TestClient

from app.db import Database
from app.elements import ElementsClient
from app.main import create_app


class NoNetworkClient(ElementsClient):
    def __init__(self) -> None:
        pass

    async def close(self) -> None:
        return None


def test_static_app_and_health_are_served(database: Database):
    app = create_app(database=database, elements_client=NoNetworkClient())

    with TestClient(app) as client:
        home = client.get("/")
        health = client.get("/api/health")

    assert home.status_code == 200
    assert "Kommune-saker" in home.text
    assert "Oppdater møter" in home.text
    assert health.json() == {"status": "ok"}


def test_topic_api_round_trips_local_data(database: Database):
    app = create_app(database=database, elements_client=NoNetworkClient())

    with TestClient(app) as client:
        created = client.post(
            "/api/topics",
            json={"name": "Skole", "query": "skole skolerute", "board_id": None},
        )
        topics = client.get("/api/topics")

    assert created.status_code == 201
    assert created.json()["name"] == "Skole"
    assert topics.json()[0]["query"] == "skole skolerute"


def test_summary_endpoint_does_not_generate_implicitly(database: Database):
    app = create_app(database=database, elements_client=NoNetworkClient())

    with TestClient(app) as client:
        response = client.get("/api/meetings/123/summary")

    assert response.status_code == 404
    assert "ikke analysert" in response.json()["detail"]


def test_meeting_without_published_agenda_has_normal_empty_state(
    database: Database,
):
    now = "2026-12-16T22:00:00+01:00"
    database.upsert_board(9, "Formannskapet", "FSK", now)
    database.upsert_meeting(
        {
            "Id": 136,
            "MeetingNumber": 1,
            "DmbId": 9,
            "StartDate": "2027-01-27T17:15:00+01:00",
            "EndDate": "2027-01-27T21:00:00+01:00",
            "MeetingRoom": "Tangenten",
            "Database": "database-id",
        },
        {
            "MO_ID": 136,
            "UT_ID": 9,
            "MO_START": "2027-01-27T17:15:00",
            "MO_SLUTT": "2027-01-27T21:00:00",
            "MO_ROM": "Tangenten",
            "Database": "database-id",
        },
        "meeting-hash",
        now,
    )
    database.commit()
    app = create_app(database=database, elements_client=NoNetworkClient())

    with TestClient(app) as client:
        meeting = client.get("/api/meetings/136")
        analyze = client.post("/api/meetings/136/analyze")

    assert meeting.status_code == 200
    assert meeting.json()["cases"] == []
    assert meeting.json()["summary"] is None
    assert analyze.status_code == 422
    assert "ingen offentlig tekst" in analyze.json()["detail"]

