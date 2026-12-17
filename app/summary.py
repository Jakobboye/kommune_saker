import asyncio
import hashlib
import json
import logging
import os
from datetime import datetime
from typing import Any, Protocol, Self, cast
from zoneinfo import ZoneInfo

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    BadRequestError,
    InternalServerError,
    NotFoundError,
)
from pydantic import BaseModel, Field, ValidationError

from .config import Settings
from .db import Database
from .documents import content_hash, fetch_and_extract, public_documents_for_case
from .documents import public_documents_for_meeting
from .elements import ElementsClient

PROMPT_VERSION = "meeting-summary-v2"
WINDOWS_PROMPT_LIMIT = 24_000
logger = logging.getLogger(__name__)


class Citation(BaseModel):
    document_id: int
    title: str
    page: int | None = None
    url: str


class CaseSummary(BaseModel):
    case_id: int
    case_number: str | None = None
    title: str
    summary: str = Field(min_length=1)
    proposed_decision: str | None = None
    economic_consequences: str | None = None
    change_since_previous: str | None = None
    importance: str | None = None
    citations: list[Citation] = Field(min_length=1)
    uncertainty: str | None = None


class MeetingSummary(BaseModel):
    overview: list[str] = Field(min_length=1, max_length=6)
    priority_cases: list[str] = []
    cases: list[CaseSummary] = Field(min_length=1)
    warnings: list[str] = []


class AgentAnswer(BaseModel):
    answer: str
    cited_case_ids: list[int] = []
    source_urls: list[str] = []


class ModelAdapter(Protocol):
    model: str

    async def json_response(self, system: str, user: str) -> dict[str, Any]:
        ...


class LocalModel:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self.model = model
        self._client = client or AsyncOpenAI(
            api_key="ollama",
            base_url=base_url,
        )
        self._owns_client = client is None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._owns_client:
            await self._client.close()

    async def json_response(self, system: str, user: str) -> dict[str, Any]:
        try:
            completion = await self._client.chat.completions.create(
                model=self.model,
                temperature=0.1,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
        except NotFoundError as exc:
            raise ValueError(
                f"Ollama-modellen '{self.model}' finnes ikke lokalt. "
                "Installer den med «ollama pull <modellnavn>» eller velg en annen modell."
            ) from exc
        except BadRequestError as exc:
            raise ValueError(
                f"Ollama-modellen '{self.model}' avviste forespørselen: "
                "teksten er lengre enn kontekstvinduet. Øk kontekstlengden i "
                "Ollama (miljøvariabelen OLLAMA_CONTEXT_LENGTH, f.eks. 16384) "
                "eller senk KOMMUNE_SAKER_OLLAMA_MAX_CONTEXT_CHARS."
            ) from exc
        except InternalServerError as exc:
            logger.exception(
                "Ollama feilet under kjøring av modellen %s: %s",
                self.model,
                exc.response.text,
            )
            raise ValueError(
                f"Ollama fikk en intern feil under kjøring av modellen '{self.model}'. "
                "Se Ollama-serverloggen for årsaken. Prøv eventuelt å starte "
                "Ollama på nytt eller bruke en mindre modell eller kontekstlengde."
            ) from exc
        except APIConnectionError as exc:
            raise ValueError(
                "Ollama er ikke tilgjengelig. Start Ollama og kontroller at "
                "modellserveren kjører på den konfigurerte adressen."
            ) from exc
        except APITimeoutError as exc:
            raise ValueError(
                f"Ollama svarte ikke innen tidsfristen for modellen '{self.model}'."
            ) from exc
        text = completion.choices[0].message.content
        if not text:
            raise ValueError("Den lokale modellen returnerte et tomt svar")
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError("Den lokale modellen returnerte ugyldig JSON") from exc
        if not isinstance(value, dict):
            raise ValueError("Modellsvaret må være et JSON-objekt")
        return cast(dict[str, Any], value)


class CopilotModel:
    def __init__(
        self,
        *,
        command: str = "copilot",
        model: str | None = None,
        timeout_seconds: int = 600,
        working_directory: str | os.PathLike[str] | None = None,
    ) -> None:
        self.model = (
            f"GitHub Copilot ({model})"
            if model
            else "GitHub Copilot (account default)"
        )
        self._command = command
        self._copilot_model = model
        self._timeout_seconds = timeout_seconds
        self._working_directory = working_directory

    async def json_response(self, system: str, user: str) -> dict[str, Any]:
        prompt = (
            f"{system}\n\n"
            "Svar med bare ett gyldig JSON-objekt, uten Markdown-code-fence.\n\n"
            f"{user}"
        )
        use_stdin = len(prompt) > WINDOWS_PROMPT_LIMIT
        candidates: list[str | None] = [self._copilot_model]
        if self._copilot_model:
            candidates.append(None)
        last_error = ""
        output = ""
        for candidate in candidates:
            arguments = [
                self._command,
                "--silent",
                "--no-ask-user",
                "--no-auto-update",
            ]
            if candidate:
                arguments.extend(["--model", candidate])
            if not use_stdin:
                arguments.extend(["--prompt", prompt])
            try:
                process = await asyncio.create_subprocess_exec(
                    *arguments,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=self._working_directory,
                )
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(
                        prompt.encode("utf-8") if use_stdin else None
                    ),
                    timeout=self._timeout_seconds,
                )
            except FileNotFoundError as exc:
                raise ValueError(
                    "GitHub Copilot CLI ble ikke funnet. Installer GitHub.Copilot "
                    "og logg inn før du analyserer møtet."
                ) from exc
            except TimeoutError as exc:
                raise ValueError(
                    f"GitHub Copilot svarte ikke innen "
                    f"{self._timeout_seconds} sekunder."
                ) from exc

            output = stdout.decode("utf-8", errors="replace").strip()
            error = stderr.decode("utf-8", errors="replace").strip()
            if process.returncode == 0:
                self.model = (
                    f"GitHub Copilot ({candidate})"
                    if candidate
                    else "GitHub Copilot (account default)"
                )
                break
            last_error = error or output or "ukjent feil"
            if not candidate or "not available" not in last_error.lower():
                raise ValueError(
                    f"GitHub Copilot CLI feilet: {last_error[:800]}"
                )
        else:
            raise ValueError(
                f"GitHub Copilot CLI feilet: {last_error[:800]}"
            )
        if not output:
            raise ValueError("GitHub Copilot returnerte et tomt svar")
        output = self._strip_json_fence(output)
        try:
            value = json.loads(output)
        except json.JSONDecodeError as exc:
            raise ValueError(
                "GitHub Copilot returnerte ikke et gyldig JSON-objekt"
            ) from exc
        if not isinstance(value, dict):
            raise ValueError("Copilot-svaret må være et JSON-objekt")
        return cast(dict[str, Any], value)

    @staticmethod
    def _strip_json_fence(value: str) -> str:
        if not value.startswith("```"):
            return value
        lines = value.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
        return value


class SummaryService:
    def __init__(
        self,
        database: Database,
        elements: ElementsClient,
        settings: Settings,
        model: ModelAdapter | None = None,
    ) -> None:
        self._database = database
        self._elements = elements
        self._settings = settings
        self._model = model

    async def analyze_meeting(self, meeting_id: int) -> dict[str, Any]:
        meeting = self._database.get_meeting(meeting_id)
        if not meeting:
            raise ValueError("Møtet er ikke hentet inn")
        if not meeting.get("database_id"):
            raise ValueError("Møtet mangler Elements-database-ID")

        await self._prepare_documents(
            meeting_id, str(meeting["database_id"])
        )
        contexts = self._database.get_case_text_context(meeting_id)
        meeting_documents = self._build_meeting_documents(
            self._database.get_meeting_text_context(meeting_id)
        )
        if (
            not contexts
            or all(row["text"] is None for row in contexts)
        ) and not meeting_documents:
            raise ValueError(
                "Det finnes ingen offentlig tekst å analysere for dette møtet"
            )
        cases = self._build_case_contexts(contexts)
        cases = self._add_metadata_sources(cases, meeting_id)
        system = (
            "Du lager nøytrale sammendrag av norske kommunevedtak på bokmål. "
            "Bruk bare de leverte kildene. Gjett aldri manglende fakta. "
            "Skille mellom forslag og faktisk vedtak. Bruk null når økonomiske "
            "konsekvenser eller endring ikke uttrykkelig fremgår. Hver sak skal "
            "ha minst én kilde fra sakens documents-liste. For en sak med "
            "metadata-kilden skal du uttrykkelig si at dokumenttekst mangler. "
            "Svar med JSON som nøyaktig følger mønsteret i spørsmålet."
        )
        source_hash = hashlib.sha256(
            "\n".join(
                self._database.get_document_hashes(meeting_id)
            ).encode()
        ).hexdigest()
        cached = self._database.get_latest_summary(meeting_id)
        configured_model = self._configured_model_name()
        if (
            cached
            and cached["source_hash"] == source_hash
            and cached["prompt_version"] == PROMPT_VERSION
            and cached["model"] == configured_model
        ):
            return {
                "meeting_id": meeting_id,
                "model": cached["model"],
                "prompt_version": cached["prompt_version"],
                "created_at": cached["created_at"],
                "summary": cached["summary"],
                "cached": True,
            }
        prompt = self._summary_prompt(meeting, cases, meeting_documents)
        response, model_name = await self._ask_model(system, prompt)
        try:
            summary = self._parse_summary(response, cases, meeting_documents)
        except ValidationError:
            # Weaker models sometimes ignore the schema; retry once with a reminder.
            retry_prompt = (
                f"{prompt}\n\nForrige svar fulgte ikke skjemaet. Svar på nytt "
                'med JSON som har toppnøklene "overview" (liste med tekst), '
                '"priority_cases", "cases" og "warnings", akkurat som i '
                "mønsteret over. Bruk norsk bokmål og ingen andre toppnøkler."
            )
            response, model_name = await self._ask_model(system, retry_prompt)
            try:
                summary = self._parse_summary(
                    response, cases, meeting_documents
                )
            except ValidationError as exc:
                raise ValueError(
                    f"Modellen {model_name} svarte ikke i det påkrevde "
                    "sammendragsformatet, heller ikke etter nytt forsøk. "
                    "Velg en mer kapabel modell under AI-agent."
                ) from exc
        self._validate_summary_sources(
            summary, cases, meeting_documents
        )
        now = datetime.now(ZoneInfo(self._settings.app_timezone)).isoformat()
        self._database.save_summary(
            meeting_id=meeting_id,
            model=model_name,
            prompt_version=PROMPT_VERSION,
            source_hash=source_hash,
            summary=summary.model_dump(),
            now=now,
        )
        self._database.commit()
        return {
            "meeting_id": meeting_id,
            "model": model_name,
            "prompt_version": PROMPT_VERSION,
            "created_at": now,
            "summary": summary.model_dump(),
            "cached": False,
        }

    async def answer(self, question: str, meeting_id: int | None) -> dict[str, Any]:
        if not question.strip():
            raise ValueError("Spørsmålet kan ikke være tomt")
        if meeting_id is None:
            raise ValueError("Velg et møte før du spør agenten")
        summary = self._database.get_latest_summary(meeting_id)
        if not summary:
            raise ValueError("Generer et sammendrag av møtet før du bruker agenten")
        system = (
            "Svar på norsk med utgangspunkt i det strukturerte møtesammendraget. "
            "Ikke bruk annen kunnskap, ikke gjett, og oppgi kildelenkene fra saken. "
            "Svar med JSON med answer, cited_case_ids og source_urls."
        )
        prompt = (
            f"Spørsmål: {question}\n\n"
            f"Møtesammendrag:\n{json.dumps(summary['summary'], ensure_ascii=False)}"
        )
        response, _ = await self._ask_model(system, prompt)
        answer = AgentAnswer.model_validate(response)
        self._validate_agent_sources(answer, summary["summary"])
        return answer.model_dump()

    async def _ask_model(
        self, system: str, prompt: str
    ) -> tuple[dict[str, Any], str]:
        if self._model is not None:
            return await self._model.json_response(system, prompt), self._model.model
        if self._settings.ai_provider == "copilot":
            model = CopilotModel(
                command=self._settings.copilot_command,
                model=self._settings.copilot_model,
                timeout_seconds=self._settings.copilot_timeout_seconds,
                working_directory=self._settings.data_dir,
            )
            return await model.json_response(system, prompt), model.model
        async with LocalModel(
            base_url=self._settings.ollama_base_url,
            model=self._settings.ollama_model,
        ) as model:
            return await model.json_response(system, prompt), model.model

    def _configured_model_name(self) -> str:
        if self._settings.ai_provider == "copilot":
            model = CopilotModel(
                command=self._settings.copilot_command,
                model=self._settings.copilot_model,
                timeout_seconds=self._settings.copilot_timeout_seconds,
                working_directory=self._settings.data_dir,
            )
            return model.model
        return self._settings.ollama_model

    async def _prepare_documents(
        self, meeting_id: int, database_id: str
    ) -> None:
        now = datetime.now(ZoneInfo(self._settings.app_timezone)).isoformat()
        meeting_detail = self._database.get_meeting_raw(meeting_id)
        if not meeting_detail:
            raise ValueError("Møtedetaljene finnes ikke lokalt")
        for document in public_documents_for_meeting(
            meeting_detail,
            database_id=database_id,
            base_url=self._settings.elements_base_url,
        ):
            await self._save_extracted_document(document, now)

        for case in self._database.get_cases(meeting_id):
            if case["protocol_restricted"]:
                continue
            detail = await self._elements.get_case(int(case["id"]))
            documents = public_documents_for_case(
                detail,
                database_id=database_id,
                base_url=self._settings.elements_base_url,
            )
            for document in documents:
                await self._save_extracted_document(document, now)
        self._database.commit()

    async def _save_extracted_document(
        self, document: Any, now: str
    ) -> None:
        raw, mime_type, chunks = await fetch_and_extract(
            self._elements, document
        )
        self._database.save_document(
            document_id=document.id,
            case_id=document.case_id,
            meeting_id=document.meeting_id,
            title=document.title,
            document_type=document.document_type,
            mime_type=mime_type.split(";", 1)[0],
            is_main=document.is_main,
            source_url=document.source_url,
            content_hash=content_hash(raw),
            chunks=[
                (
                    chunk.index,
                    chunk.page_start,
                    chunk.page_end,
                    chunk.text,
                )
                for chunk in chunks
            ],
            now=now,
        )

    @staticmethod
    def _build_case_contexts(
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        cases: dict[int, dict[str, Any]] = {}
        for row in rows:
            case = cases.setdefault(
                int(row["case_id"]),
                {
                    "case_id": int(row["case_id"]),
                    "case_number": row["case_number"],
                    "title": row["case_title"],
                    "protocol_published": bool(row["protocol_published"]),
                    "documents": [],
                },
            )
            if row["text"]:
                case["documents"].append(
                    {
                        "document_id": row["document_id"],
                        "title": row["document_title"],
                        "page": row["page_start"],
                        "url": row["source_url"],
                        "text": row["text"],
                    }
                )
        return list(cases.values())

    @staticmethod
    def _build_meeting_documents(
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        return [
            {
                "document_id": row["document_id"],
                "title": row["document_title"],
                "page": row["page_start"],
                "url": row["source_url"],
                "text": row["text"],
            }
            for row in rows
            if row["text"]
        ]

    def _add_metadata_sources(
        self, cases: list[dict[str, Any]], meeting_id: int
    ) -> list[dict[str, Any]]:
        meeting_url = (
            f"{self._settings.elements_base_url.rstrip('/')}/"
            f"{self._settings.elements_tenant}/DmbMeeting/{meeting_id}"
        )
        for case in cases:
            if case["documents"]:
                continue
            case["documents"].append(
                {
                    "document_id": 0,
                    "title": "Elements – saksliste og møteinformasjon",
                    "page": None,
                    "url": meeting_url,
                    "text": (
                        "Det finnes ingen uthentet offentlig dokumenttekst for "
                        f"{case['case_number'] or 'saken'}: {case['title']}. "
                        "Bare tittelen og møtemetadata kan oppsummeres."
                    ),
                }
            )
        return cases

    @classmethod
    def _parse_summary(
        cls,
        response: dict[str, Any],
        cases: list[dict[str, Any]],
        meeting_documents: list[dict[str, Any]] | None,
    ) -> MeetingSummary:
        response = cls._fill_missing_citations(
            response, cases, meeting_documents
        )
        response = cls._canonicalize_citations(
            response, cases, meeting_documents
        )
        return MeetingSummary.model_validate(response)

    @staticmethod
    def _fill_missing_citations(
        response: dict[str, Any],
        cases: list[dict[str, Any]],
        meeting_documents: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        documents_by_case: dict[int, list[dict[str, Any]]] = {
            int(case["case_id"]): cast(
                list[dict[str, Any]], case["documents"]
            )
            for case in cases
        }
        response_cases_value = response.get("cases")
        if not isinstance(response_cases_value, list):
            return response
        response_cases = cast(list[Any], response_cases_value)
        for raw_response_case in response_cases:
            if not isinstance(raw_response_case, dict):
                continue
            response_case = cast(dict[str, Any], raw_response_case)
            citations = response_case.get("citations")
            if isinstance(citations, list) and citations:
                continue
            raw_case_id = response_case.get("case_id")
            if not isinstance(raw_case_id, (int, str)):
                continue
            case_id = int(raw_case_id)
            documents = documents_by_case.get(case_id)
            if (
                meeting_documents
                and (
                    not documents
                    or all(int(document["document_id"]) == 0 for document in documents)
                )
            ):
                documents = meeting_documents
            if not documents:
                continue
            source = documents[0]
            response_case["citations"] = [
                {
                    "document_id": int(source["document_id"]),
                    "title": str(source["title"]),
                    "page": source["page"],
                    "url": str(source["url"]),
                }
            ]
            if int(source["document_id"]) == 0:
                uncertainty = response_case.get("uncertainty")
                note = (
                    "Ingen publisert dokumenttekst ble funnet; oppsummeringen "
                    "bygger bare på møtets saksliste."
                )
                response_case["uncertainty"] = (
                    f"{uncertainty} {note}".strip()
                    if isinstance(uncertainty, str) and uncertainty
                    else note
                )
        return response

    @staticmethod
    def _validate_summary_sources(
        summary: MeetingSummary,
        cases: list[dict[str, Any]],
        meeting_documents: list[dict[str, Any]] | None = None,
    ) -> None:
        contexts = {
            int(case["case_id"]): {
                (
                    int(document["document_id"]),
                    str(document["title"]),
                    document["page"],
                    str(document["url"]),
                )
                for document in case["documents"]
            }
            for case in cases
        }
        meeting_sources = {
            (
                int(document["document_id"]),
                str(document["title"]),
                document["page"],
                str(document["url"]),
            )
            for document in meeting_documents or []
        }
        for case in summary.cases:
            allowed = contexts.get(case.case_id)
            if allowed is None:
                raise ValueError(
                    f"Modellen viste til en ukjent sak: {case.case_id}"
                )
            for citation in case.citations:
                source = (
                    citation.document_id,
                    citation.title,
                    citation.page,
                    citation.url,
                )
                if source not in allowed and source not in meeting_sources:
                    raise ValueError(
                        "Modellen laget en kildehenvisning som ikke finnes i "
                        "dokumentgrunnlaget"
                    )

    @staticmethod
    def _canonicalize_citations(
        response: dict[str, Any],
        cases: list[dict[str, Any]],
        meeting_documents: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        documents_by_case = {
            int(case["case_id"]): cast(
                list[dict[str, Any]], case["documents"]
            )
            for case in cases
        }
        response_cases_value = response.get("cases")
        if not isinstance(response_cases_value, list):
            return response
        for raw_response_case in cast(list[Any], response_cases_value):
            if not isinstance(raw_response_case, dict):
                continue
            response_case = cast(dict[str, Any], raw_response_case)
            raw_case_id = response_case.get("case_id")
            if not isinstance(raw_case_id, (int, str)):
                continue
            case_documents = documents_by_case.get(int(raw_case_id), [])
            trusted_documents = list(case_documents)
            trusted_documents.extend(meeting_documents or [])
            raw_citations = response_case.get("citations")
            if not isinstance(raw_citations, list):
                raw_citations = []

            repaired: list[dict[str, Any]] = []
            changed = False
            for raw_citation in cast(list[Any], raw_citations):
                if not isinstance(raw_citation, dict):
                    changed = True
                    continue
                citation = cast(dict[str, Any], raw_citation)
                matched = SummaryService._find_trusted_document(
                    citation, trusted_documents
                )
                if matched is None:
                    changed = True
                    continue
                normalized: dict[str, Any] = {
                    "document_id": int(matched["document_id"]),
                    "title": str(matched["title"]),
                    "page": matched["page"],
                    "url": str(matched["url"]),
                }
                repaired.append(normalized)
                if any(citation.get(key) != normalized[key] for key in normalized):
                    changed = True

            if not repaired and trusted_documents:
                source = trusted_documents[0]
                repaired = [
                    {
                        "document_id": int(source["document_id"]),
                        "title": str(source["title"]),
                        "page": source["page"],
                        "url": str(source["url"]),
                    }
                ]
                changed = True

            response_case["citations"] = repaired
            if changed:
                uncertainty = response_case.get("uncertainty")
                note = (
                    "Kildehenvisningen ble normalisert mot appens dokumentgrunnlag."
                )
                response_case["uncertainty"] = (
                    f"{uncertainty} {note}".strip()
                    if isinstance(uncertainty, str) and uncertainty
                    else note
                )
        return response

    @staticmethod
    def _find_trusted_document(
        citation: dict[str, Any],
        documents: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        citation_id = citation.get("document_id")
        citation_url = citation.get("url")
        for document in documents:
            normalized_id: int | None = None
            if isinstance(citation_id, int):
                normalized_id = citation_id
            elif isinstance(citation_id, str) and citation_id.isdigit():
                normalized_id = int(citation_id)
            if (
                normalized_id is not None
                and int(document["document_id"]) == normalized_id
            ):
                return document
            if (
                isinstance(citation_url, str)
                and citation_url == str(document["url"])
            ):
                return document
        return None

    @staticmethod
    def _validate_agent_sources(
        answer: AgentAnswer, summary: dict[str, Any]
    ) -> None:
        known_case_ids = {int(case["case_id"]) for case in summary["cases"]}
        known_urls = {
            str(citation["url"])
            for case in summary["cases"]
            for citation in case["citations"]
        }
        if any(case_id not in known_case_ids for case_id in answer.cited_case_ids):
            raise ValueError("Agenten viste til en sak utenfor møtet")
        if any(url not in known_urls for url in answer.source_urls):
            raise ValueError("Agenten viste til en kilde utenfor sammendraget")

    def _summary_prompt(
        self,
        meeting: dict[str, Any],
        cases: list[dict[str, Any]],
        meeting_documents: list[dict[str, Any]] | None = None,
    ) -> str:
        citation_example = (
            '{"document_id":1,"title":"Saksframlegg","page":1,'
            '"url":"/Documents/ShowDocument/..."}'
        )
        case_contexts, meeting_contexts = self._limit_context_for_credits(
            cases, meeting_documents or []
        )
        return f"""
Lag et møte- og sakssammendrag for:
Møte: {meeting["board_name"]}, {meeting["start_at"]}

Returner ett JSON-objekt med:
{{
  "overview": ["punkt 1", "punkt 2"],
  "priority_cases": ["begrunnelse for viktig sak"],
  "cases": [{{
    "case_id": 123,
    "case_number": "PS 1/2027",
    "title": "Tittel",
    "summary": "1–3 setninger",
    "proposed_decision": null,
    "economic_consequences": null,
    "change_since_previous": null,
    "importance": null,
    "citations": [{citation_example}],
    "uncertainty": null
  }}],
  "warnings": ["mangler eller annen usikkerhet"]
}}

Kildemateriale:
{json.dumps(case_contexts, ensure_ascii=False)}

Møteprotokoll og andre møteomfattende dokumenter:
{json.dumps(meeting_contexts, ensure_ascii=False)}
""".strip()

    def _limit_context_for_credits(
        self,
        cases: list[dict[str, Any]],
        meeting_documents: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if self._settings.ai_provider == "ollama":
            total_limit = max(2_000, self._settings.ollama_max_context_chars)
            meeting_limit = total_limit // 4
        else:
            total_limit = max(8_000, self._settings.copilot_max_context_chars)
            meeting_limit = min(
                self._settings.copilot_max_meeting_chars,
                total_limit,
            )
        bounded_meeting = self._limit_documents(
            meeting_documents, meeting_limit
        )
        remaining = max(
            0,
            total_limit
            - sum(len(document["text"]) for document in bounded_meeting),
        )
        case_count = max(1, len(cases))
        per_case_limit = min(
            self._settings.copilot_max_chars_per_case,
            max(800, remaining // case_count),
        )
        bounded_cases: list[dict[str, Any]] = []
        for case in cases:
            bounded = dict(case)
            bounded["documents"] = self._limit_documents(
                cast(list[dict[str, Any]], case["documents"]),
                per_case_limit,
            )
            bounded_cases.append(bounded)
        return bounded_cases, bounded_meeting

    @staticmethod
    def _limit_documents(
        documents: list[dict[str, Any]], limit: int
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        remaining = limit
        bounded: list[dict[str, Any]] = []
        for document in documents:
            if remaining <= 0:
                break
            copy = dict(document)
            text = str(document.get("text") or "")
            if len(text) > remaining:
                copy["text"] = (
                    text[:remaining].rstrip()
                    + "\n[... tekst forkortet for å redusere AI-forbruk ...]"
                )
                bounded.append(copy)
                break
            copy["text"] = text
            bounded.append(copy)
            remaining -= len(text)
        return bounded

