import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import settings
from .db import Database
from .elements import ElementsClient, ElementsContractError, create_client_from_settings
from .summary import SummaryService
from .sync import SyncService


class SyncRequest(BaseModel):
    year: int = Field(ge=2020, le=2100)
    board_ids: list[int] | None = None
    include_recent_year: bool = True


class AgentRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    meeting_id: int | None = None


class TopicRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    query: str = Field(min_length=1, max_length=200)
    board_id: int | None = None


class AISettingsRequest(BaseModel):
    provider: Literal["copilot", "ollama"]
    copilot_model: str | None = Field(default=None, max_length=200)
    ollama_model: str = Field(min_length=1, max_length=200)


def source_meeting_url(meeting_id: int) -> str:
    return (
        f"{settings.elements_base_url}/{settings.elements_tenant}"
        f"/DmbMeeting/{meeting_id}"
    )


async def available_ollama_models() -> tuple[bool, list[str]]:
    tags_base = settings.ollama_base_url
    if tags_base.endswith("/v1"):
        tags_base = tags_base[:-3]
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(f"{tags_base.rstrip('/')}/api/tags")
            response.raise_for_status()
            payload = response.json()
            models = [
                str(model["name"])
                for model in payload.get("models", [])
                if isinstance(model, dict) and model.get("name")
            ]
            return True, models
    except (httpx.HTTPError, ValueError):
        return False, []


def create_app(
    *,
    database: Database | None = None,
    elements_client: ElementsClient | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        app.state.database = database or Database(settings.database_path)
        provider = app.state.database.get_setting("ai.provider")
        copilot_model = app.state.database.get_setting("ai.copilot_model")
        ollama_model = app.state.database.get_setting("ai.ollama_model")
        if provider in ("copilot", "ollama"):
            settings.ai_provider = provider
        if copilot_model is not None:
            settings.copilot_model = copilot_model or None
        if ollama_model:
            settings.ollama_model = ollama_model
        app.state.elements_client = (
            elements_client or create_client_from_settings(settings)
        )
        yield
        await app.state.elements_client.close()
        if database is None:
            app.state.database.close()

    app = FastAPI(
        title="Kommune-saker",
        version="0.1.0",
        description="Lokal oversikt over Nesodden kommunes møter og saker",
        lifespan=lifespan,
    )
    allowed_origins = os.getenv("KOMMUNE_SAKER_ALLOWED_ORIGINS", "").split(",")
    origins = [origin.strip() for origin in allowed_origins if origin.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
            allow_headers=["Content-Type"],
        )

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/settings/ai")
    async def get_ai_settings() -> dict[str, Any]:
        ollama_available, available_models = await available_ollama_models()
        return {
            "provider": settings.ai_provider,
            "copilot_model": settings.copilot_model,
            "ollama_model": settings.ollama_model,
            "ollama_available": ollama_available,
            "available_ollama_models": available_models,
        }

    @app.patch("/api/settings/ai")
    async def update_ai_settings(
        request: Request,
        payload: AISettingsRequest,
    ) -> dict[str, Any]:
        copilot_model = (
            payload.copilot_model.strip()
            if payload.copilot_model and payload.copilot_model.strip()
            else None
        )
        ollama_model = payload.ollama_model.strip()

        settings.ai_provider = payload.provider
        settings.copilot_model = copilot_model
        settings.ollama_model = ollama_model

        database = request.app.state.database
        database.set_setting("ai.provider", payload.provider)
        database.set_setting(
            "ai.copilot_model",
            copilot_model or "",
        )
        database.set_setting("ai.ollama_model", ollama_model)
        database.commit()

        ollama_available, available_models = await available_ollama_models()
        return {
            "provider": settings.ai_provider,
            "copilot_model": settings.copilot_model,
            "ollama_model": settings.ollama_model,
            "ollama_available": ollama_available,
            "available_ollama_models": available_models,
        }

    @app.get("/api/boards")
    async def boards(request: Request) -> list[dict[str, Any]]:
        return request.app.state.database.list_boards()

    @app.get("/api/meetings")
    async def meetings(
        request: Request,
        board_id: int | None = None,
        q: str | None = Query(default=None, min_length=1, max_length=100),
        include_past: bool = False,
    ) -> list[dict[str, Any]]:
        now = datetime.now(ZoneInfo(settings.app_timezone)).isoformat()
        records = request.app.state.database.list_meetings(
            board_id=board_id,
            query=q,
            upcoming_only=not include_past,
            now=now,
        )
        return [{**record, "source_url": source_meeting_url(record["id"])} for record in records]

    @app.get("/api/meetings/{meeting_id}")
    async def meeting(request: Request, meeting_id: int) -> dict[str, Any]:
        stored = request.app.state.database.get_meeting(meeting_id)
        if not stored:
            raise HTTPException(status_code=404, detail="Møtet er ikke hentet inn")
        return {
            **stored,
            "source_url": source_meeting_url(meeting_id),
            "cases": request.app.state.database.get_cases(meeting_id),
            "changes": request.app.state.database.get_changes(meeting_id),
            "summary": request.app.state.database.get_latest_summary(meeting_id),
        }

    @app.get("/api/reminders")
    async def reminders(request: Request) -> list[dict[str, Any]]:
        zone = ZoneInfo(settings.app_timezone)
        now = datetime.now(zone)
        limit = (now + timedelta(days=7)).isoformat()
        return [
            record
            for record in request.app.state.database.list_meetings(
                upcoming_only=True, now=now.isoformat()
            )
            if record["start_at"] <= limit
        ]

    @app.post("/api/sync")
    async def sync(request: Request, payload: SyncRequest) -> dict[str, Any]:
        service = SyncService(
            request.app.state.database,
            request.app.state.elements_client,
            settings,
        )
        try:
            current_year = datetime.now(
                ZoneInfo(settings.app_timezone)
            ).year
            years = [payload.year]
            if payload.include_recent_year and current_year != payload.year:
                years.append(current_year)
            results = [
                await service.sync_year(year, payload.board_ids)
                for year in years
            ]
            return {
                "year": payload.year,
                "years": years,
                "imported": sum(result["imported"] for result in results),
                "updated": sum(result["updated"] for result in results),
                "skipped": sum(result["skipped"] for result in results),
                "completed_at": results[-1]["completed_at"],
            }
        except ElementsContractError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/meetings/{meeting_id}/summary")
    async def get_summary(request: Request, meeting_id: int) -> dict[str, Any]:
        summary = request.app.state.database.get_latest_summary(meeting_id)
        if not summary:
            raise HTTPException(
                status_code=404, detail="Dette møtet er ikke analysert ennå"
            )
        return {"meeting_id": meeting_id, **summary}

    @app.post("/api/meetings/{meeting_id}/analyze")
    async def analyze_meeting(
        request: Request, meeting_id: int
    ) -> dict[str, Any]:
        service = SummaryService(
            request.app.state.database,
            request.app.state.elements_client,
            settings,
        )
        try:
            return await service.analyze_meeting(meeting_id)
        except ElementsContractError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/agent")
    async def agent(request: Request, payload: AgentRequest) -> dict[str, Any]:
        service = SummaryService(
            request.app.state.database,
            request.app.state.elements_client,
            settings,
        )
        try:
            answer = await service.answer(payload.question, payload.meeting_id)
            if settings.ai_provider == "copilot":
                model_name = (
                    f"GitHub Copilot ({settings.copilot_model})"
                    if settings.copilot_model
                    else "GitHub Copilot (account default)"
                )
            else:
                model_name = settings.ollama_model
            return {"model": model_name, **answer}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/topics")
    async def topics(request: Request) -> list[dict[str, Any]]:
        return request.app.state.database.list_topics()

    @app.post("/api/topics", status_code=201)
    async def create_topic(
        request: Request, payload: TopicRequest
    ) -> dict[str, Any]:
        topic_id = request.app.state.database.add_topic(
            payload.name, payload.query, payload.board_id
        )
        return {"id": topic_id, **payload.model_dump()}

    static_dir = os.path.join(os.path.dirname(__file__), "static")
    static_dir = os.path.abspath(static_dir)
    if os.path.isdir(static_dir):
        app.mount(
            "/",
            StaticFiles(directory=static_dir, html=True),
            name="frontend",
        )
    else:
        @app.get("/")
        async def root() -> dict[str, str]:
            return {
                "message": "Kommune-saker API kjører. Frontend-mappen mangler."
            }

    return app


app = create_app()

