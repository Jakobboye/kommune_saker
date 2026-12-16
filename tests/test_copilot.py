import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

import pytest

from app.config import Settings
from app.db import Database
from app.elements import ElementsClient
from app.summary import CopilotModel
from app.summary import WINDOWS_PROMPT_LIMIT
from app.summary import SummaryService


class FakeProcess:
    def __init__(
        self,
        output: str,
        returncode: int = 0,
        error: str = "",
        expected_stdin: bytes | None = None,
    ) -> None:
        self._output = output.encode()
        self._error = error.encode()
        self._expected_stdin = expected_stdin
        self.returncode = returncode

    async def communicate(self, input_value: bytes | None):
        assert input_value == self._expected_stdin
        return self._output, self._error


class DummyElements(ElementsClient):
    def __init__(self) -> None:
        pass


def test_copilot_is_default_provider(tmp_path: Path):
    settings = Settings(data_dir=tmp_path)

    assert settings.ai_provider == "copilot"


@pytest.mark.asyncio
async def test_copilot_model_uses_programmatic_stdio(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    calls: list[tuple[list[str], dict[str, Any]]] = []

    async def fake_exec(*arguments: str, **kwargs: object):
        calls.append((list(arguments), kwargs))
        return FakeProcess(
            json.dumps({"overview": ["Offentlig sak"], "cases": []})
        )

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    model = CopilotModel(
        command="copilot-test",
        model="gpt-test",
        working_directory=tmp_path,
    )

    result = await model.json_response("Return JSON", "Meeting data")

    assert result["overview"] == ["Offentlig sak"]
    assert calls[0][0] == [
        "copilot-test",
        "--silent",
        "--no-ask-user",
        "--no-auto-update",
        "--model",
        "gpt-test",
        "--prompt",
        "Return JSON\n\n"
        "Svar med bare ett gyldig JSON-objekt, uten Markdown-code-fence.\n\n"
        "Meeting data",
    ]
    assert calls[0][1]["cwd"] == tmp_path


@pytest.mark.asyncio
async def test_copilot_model_reports_installation_error(
    monkeypatch: pytest.MonkeyPatch
):
    async def missing_exec(*args: str, **kwargs: object):
        del args, kwargs
        raise FileNotFoundError("missing")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing_exec)
    model = CopilotModel(command="missing-copilot")

    with pytest.raises(ValueError, match="ble ikke funnet"):
        await model.json_response("Return JSON", "Meeting data")


@pytest.mark.asyncio
async def test_copilot_model_pipes_long_prompts_to_stdin(
    monkeypatch: pytest.MonkeyPatch
):
    long_user_prompt = "x" * WINDOWS_PROMPT_LIMIT

    async def fake_exec(*arguments: str, **kwargs: object):
        del kwargs
        assert "--prompt" not in arguments
        return FakeProcess(
            json.dumps({"ok": True}),
            expected_stdin=(
                "Return JSON\n\n"
                "Svar med bare ett gyldig JSON-objekt, uten Markdown-code-fence.\n\n"
                + long_user_prompt
            ).encode("utf-8"),
        )

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    model = CopilotModel(command="copilot-test")

    result = await model.json_response("Return JSON", long_user_prompt)

    assert result == {"ok": True}


@pytest.mark.asyncio
async def test_summary_service_selects_copilot_provider(
    monkeypatch: pytest.MonkeyPatch, database: Database, settings: Settings
):
    settings.ai_provider = "copilot"

    async def fake_exec(*arguments: str, **kwargs: object):
        assert arguments[0] == "copilot"
        del kwargs
        return FakeProcess(json.dumps({"ok": True}))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    service = SummaryService(database, DummyElements(), settings)
    ask_model = cast(
        Callable[[str, str], Awaitable[tuple[dict[str, Any], str]]],
        getattr(service, "_ask_model"),
    )

    result, model_name = await ask_model("Return JSON", "Meeting data")

    assert result == {"ok": True}
    assert model_name == "GitHub Copilot"
