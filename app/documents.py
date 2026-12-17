import hashlib
import io
import re
from dataclasses import dataclass
from typing import Any, cast

from docx import Document
from pypdf import PdfReader

from .elements import ElementsClient


class DocumentPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class PublicDocument:
    id: int
    case_id: int | None
    meeting_id: int
    registry_entry_id: int | None
    title: str
    document_type: str | None
    is_main: bool
    source_url: str


@dataclass(frozen=True)
class ExtractedChunk:
    index: int
    page_start: int | None
    page_end: int | None
    text: str


def public_documents_for_case(
    case_detail: dict[str, Any],
    *,
    database_id: str,
    base_url: str,
) -> list[PublicDocument]:
    if bool(case_detail.get("ProtocolRestricted")):
        return []
    registry_entry = case_detail.get("RegistryEntry") or {}
    registry_entry_id = registry_entry.get("Id")
    if registry_entry_id is None:
        return []
    case_id = case_detail.get("Id")
    meeting_id = case_detail.get("MeetingId") or (
        case_detail.get("Meeting") or {}
    ).get("Id")
    if case_id is None or meeting_id is None:
        raise DocumentPolicyError("Saken mangler ID eller møte-ID")

    documents: list[PublicDocument] = []
    for link in registry_entry.get("Documents") or []:
        description = link.get("DocumentDescription") or link
        document_id = description.get("Id") or link.get("DocumentId")
        if document_id is None:
            continue
        if (
            description.get("IsRestricted")
            or link.get("IsRestricted")
            or registry_entry.get("IsRestricted")
        ):
            continue
        published = description.get("IsPublished")
        if published is False:
            continue
        title = (
            description.get("Title")
            or link.get("Title")
            or f"Dokument {document_id}"
        )
        documents.append(
            PublicDocument(
                id=int(document_id),
                case_id=int(case_id),
                meeting_id=int(meeting_id),
                registry_entry_id=int(registry_entry_id),
                title=str(title),
                document_type=link.get("DocumentLinkTypeId"),
                is_main=bool(link.get("IsMainDocument"))
                or link.get("DocumentLinkTypeId") == "SF",
                source_url=(
                    f"{base_url.rstrip('/')}/Documents/ShowDocument/{database_id}/"
                    f"{registry_entry_id}/{document_id}"
                ),
            )
        )
    return documents


def public_documents_for_meeting(
    meeting_detail: dict[str, Any],
    *,
    database_id: str,
    base_url: str,
) -> list[PublicDocument]:
    meeting_id = meeting_detail.get("Id")
    if meeting_id is None:
        raise DocumentPolicyError("Møtet mangler ID")

    documents: list[PublicDocument] = []
    raw_meeting_documents = meeting_detail.get("MeetingDocuments")
    if not isinstance(raw_meeting_documents, list):
        return documents
    for raw_document in raw_meeting_documents:
        if not isinstance(raw_document, dict):
            continue
        meeting_document = cast(dict[str, Any], raw_document)
        if (
            meeting_document.get("IsRestricted")
            or meeting_document.get("DmbDocumentTypeId") != "MP"
        ):
            continue
        document_id = meeting_document.get("Id")
        if document_id is None:
            continue
        documents.append(
            PublicDocument(
                id=int(document_id),
                case_id=None,
                meeting_id=int(meeting_id),
                registry_entry_id=None,
                title=str(meeting_document.get("Title") or "Møteprotokoll"),
                document_type="MP",
                is_main=True,
                source_url=(
                    f"{base_url.rstrip('/')}/Documents/ShowMeetingDocument/"
                    f"{database_id}/{meeting_id}/MP/{document_id}"
                ),
            )
        )
    return documents


async def fetch_and_extract(
    client: ElementsClient, document: PublicDocument
) -> tuple[bytes, str, list[ExtractedChunk]]:
    raw, content_type, content_disposition = await client.get_bytes(
        document.source_url
    )
    filename = extract_filename(content_disposition)
    chunks = extract_chunks(raw, content_type=content_type, filename=filename)
    return raw, content_type, chunks


def extract_chunks(
    data: bytes,
    *,
    content_type: str,
    filename: str | None = None,
) -> list[ExtractedChunk]:
    normalized_type = content_type.split(";", 1)[0].strip().lower()
    normalized_name = (filename or "").lower()
    if normalized_type == "application/pdf" or normalized_name.endswith(".pdf"):
        return _extract_pdf(data)
    if (
        normalized_type
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        or normalized_name.endswith(".docx")
    ):
        return _extract_docx(data)
    if normalized_type.startswith("text/") or normalized_name.endswith(".txt"):
        return chunk_text(data.decode("utf-8", errors="replace"), page=None)
    if normalized_type.startswith("image/") or normalized_name.endswith(
        (".png", ".jpg", ".jpeg", ".gif", ".webp", ".tif", ".tiff")
    ):
        return []
    raise DocumentPolicyError(
        f"Støtter ikke dokumenttypen {normalized_type or 'ukjent'}"
    )


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_filename(content_disposition: str | None) -> str | None:
    if not content_disposition:
        return None
    match = re.search(
        r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?',
        content_disposition,
        flags=re.IGNORECASE,
    )
    return match.group(1) if match else None


def _extract_pdf(data: bytes) -> list[ExtractedChunk]:
    reader = PdfReader(io.BytesIO(data), strict=False)
    chunks: list[ExtractedChunk] = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue
        page_chunks = chunk_text(text, page=page_number)
        offset = len(chunks)
        chunks.extend(
            ExtractedChunk(
                index=offset + chunk.index,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                text=chunk.text,
            )
            for chunk in page_chunks
        )
    return chunks


def _extract_docx(data: bytes) -> list[ExtractedChunk]:
    document = Document(io.BytesIO(data))
    paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            paragraphs.append(" | ".join(cell.text.strip() for cell in row.cells))
    return chunk_text("\n".join(part for part in paragraphs if part), page=None)


def chunk_text(
    text: str, *, page: int | None, max_characters: int = 8_000
) -> list[ExtractedChunk]:
    normalized = re.sub(r"\s+\n", "\n", text).strip()
    normalized = re.sub(r"[ \t]+", " ", normalized)
    if not normalized:
        return []
    chunks: list[ExtractedChunk] = []
    position = 0
    while position < len(normalized):
        boundary = min(position + max_characters, len(normalized))
        if boundary < len(normalized):
            paragraph_boundary = normalized.rfind("\n", position, boundary)
            space_boundary = normalized.rfind(" ", position, boundary)
            boundary = max(
                paragraph_boundary,
                space_boundary,
                position + (max_characters // 2),
            )
        chunks.append(
            ExtractedChunk(
                index=len(chunks),
                page_start=page,
                page_end=page,
                text=normalized[position:boundary].strip(),
            )
        )
        position = boundary
    return chunks

