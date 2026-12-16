import json

from app.documents import extract_chunks, public_documents_for_case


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


def test_document_fixture_contract_shape_can_be_json_serialized():
    detail = {
        "Id": 12,
        "MeetingId": 8,
        "RegistryEntry": {"Id": 99, "Documents": []},
    }
    assert json.loads(json.dumps(detail)) == detail
