import json

from app.documents import (
    extract_chunks,
    public_documents_for_case,
    public_documents_for_meeting,
)


def test_public_documents_ignore_restricted_entries():
    detail = {
        "Id": 12,
        "MeetingId": 8,
        "ProtocolRestricted": False,
        "RegistryEntry": {
            "Id": 99,
            "Documents": [
                {
                    "DocumentLinkTypeId": "SF",
                    "IsMainDocument": True,
                    "DocumentDescription": {
                        "Id": 101,
                        "Title": "Saksframlegg",
                        "IsPublished": True,
                        "IsRestricted": False,
                    },
                },
                {
                    "DocumentDescription": {
                        "Id": 102,
                        "Title": "Skjermet",
                        "IsPublished": True,
                        "IsRestricted": True,
                    }
                },
            ],
        },
    }

    documents = public_documents_for_case(
        detail,
        database_id="database-id",
        base_url="https://elements.example/publikum",
    )

    assert len(documents) == 1
    assert documents[0].source_url == (
        "https://elements.example/publikum/Documents/ShowDocument/database-id/99/101"
    )
    assert documents[0].is_main


def test_text_extraction_is_chunked_and_normalized():
    chunks = extract_chunks(
        "Første setning.  Andre setning.".encode(),
        content_type="text/plain; charset=utf-8",
    )

    assert len(chunks) == 1
    assert chunks[0].text == "Første setning. Andre setning."


def test_image_documents_are_skipped_without_failing_analysis():
    chunks = extract_chunks(b"not decoded as OCR", content_type="image/png")

    assert chunks == []


def test_image_filename_is_skipped_when_mime_type_is_generic():
    chunks = extract_chunks(
        b"not decoded as OCR",
        content_type="application/octet-stream",
        filename="vedlegg.PNG",
    )

    assert chunks == []


def test_document_fixture_contract_shape_can_be_json_serialized():
    detail = {
        "Id": 12,
        "MeetingId": 8,
        "RegistryEntry": {"Id": 99, "Documents": []},
    }
    assert json.loads(json.dumps(detail)) == detail


def test_public_documents_include_only_open_meeting_protocols():
    documents = public_documents_for_meeting(
        {
            "Id": 94,
            "MeetingDocuments": [
                {
                    "Id": 599,
                    "Title": "Forside",
                    "DmbDocumentTypeId": "FI",
                    "IsRestricted": False,
                },
                {
                    "Id": 601,
                    "Title": "Møteprotokoll",
                    "DmbDocumentTypeId": "MP",
                    "IsRestricted": False,
                },
                {
                    "Id": 602,
                    "Title": "Skjermet",
                    "DmbDocumentTypeId": "MP",
                    "IsRestricted": True,
                },
            ],
        },
        database_id="database-id",
        base_url="https://elements.example/publikum",
    )

    assert len(documents) == 1
    assert documents[0].id == 601
    assert documents[0].case_id is None
    assert documents[0].source_url.endswith(
        "/ShowMeetingDocument/database-id/94/MP/601"
    )
