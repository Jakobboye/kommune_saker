import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._initialize()

    def close(self) -> None:
        self._connection.close()

    def _initialize(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS schema_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS boards (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                short_code TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS meetings (
                id INTEGER PRIMARY KEY,
                board_id INTEGER NOT NULL REFERENCES boards(id),
                number INTEGER,
                start_at TEXT NOT NULL,
                end_at TEXT,
                place TEXT,
                room TEXT,
                database_id TEXT,
                first_seen_at TEXT NOT NULL,
                last_synced_at TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                raw_json TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS meetings_start_idx
                ON meetings(start_at);
            CREATE INDEX IF NOT EXISTS meetings_board_idx
                ON meetings(board_id, start_at);

            CREATE TABLE IF NOT EXISTS cases (
                id INTEGER PRIMARY KEY,
                meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                sequence_number INTEGER,
                case_year INTEGER,
                case_type TEXT,
                case_number TEXT,
                title TEXT NOT NULL,
                protocol_published INTEGER NOT NULL DEFAULT 0,
                protocol_restricted INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER,
                source_hash TEXT NOT NULL,
                raw_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS cases_meeting_idx
                ON cases(meeting_id, sort_order, sequence_number);

            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY,
                case_id INTEGER REFERENCES cases(id) ON DELETE CASCADE,
                meeting_id INTEGER REFERENCES meetings(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                document_type TEXT,
                mime_type TEXT,
                is_main INTEGER NOT NULL DEFAULT 0,
                is_restricted INTEGER NOT NULL DEFAULT 0,
                source_url TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS document_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                chunk_index INTEGER NOT NULL,
                page_start INTEGER,
                page_end INTEGER,
                text TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS summaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                meeting_id INTEGER REFERENCES meetings(id) ON DELETE CASCADE,
                case_id INTEGER REFERENCES cases(id) ON DELETE CASCADE,
                model TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                source_hash TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                entity_id INTEGER NOT NULL,
                field_name TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT,
                detected_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS followed_topics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                query TEXT NOT NULL,
                board_id INTEGER REFERENCES boards(id)
            );

            CREATE TABLE IF NOT EXISTS reminders (
                meeting_id INTEGER PRIMARY KEY REFERENCES meetings(id) ON DELETE CASCADE,
                shown_at TEXT,
                dismissed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS sync_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                year INTEGER NOT NULL,
                status TEXT NOT NULL,
                message TEXT
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        self._connection.execute(
            "INSERT OR IGNORE INTO schema_meta(key, value) VALUES ('version', '1')"
        )
        self._connection.commit()

    def has_meeting(self, meeting_id: int) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM meetings WHERE id = ?", (meeting_id,)
        ).fetchone()
        return row is not None

    def get_setting(self, key: str) -> str | None:
        row = self._connection.execute(
            "SELECT value FROM app_settings WHERE key = ?", (key,)
        ).fetchone()
        return str(row["value"]) if row else None

    def set_setting(self, key: str, value: str) -> None:
        self._connection.execute(
            """
            INSERT INTO app_settings(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )

    def upsert_board(
        self, board_id: int, name: str, short_code: str | None, now: str
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO boards(id, name, short_code, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                short_code = COALESCE(excluded.short_code, boards.short_code),
                updated_at = excluded.updated_at
            """,
            (board_id, name, short_code, now),
        )

    def upsert_meeting(
        self,
        meeting: dict[str, Any],
        list_record: dict[str, Any],
        content_hash: str,
        now: str,
    ) -> None:
        meeting_id = int(meeting.get("Id") or list_record["MO_ID"])
        old = self._connection.execute(
            "SELECT content_hash FROM meetings WHERE id = ?", (meeting_id,)
        ).fetchone()
        if old and old["content_hash"] != content_hash:
            self._record_change(
                "meeting",
                meeting_id,
                "content",
                old["content_hash"],
                content_hash,
                now,
            )
        self._connection.execute(
            """
            INSERT INTO meetings(
                id, board_id, number, start_at, end_at, place, room,
                database_id, first_seen_at, last_synced_at, content_hash, raw_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                board_id = excluded.board_id,
                number = excluded.number,
                start_at = excluded.start_at,
                end_at = excluded.end_at,
                place = excluded.place,
                room = excluded.room,
                database_id = excluded.database_id,
                last_synced_at = excluded.last_synced_at,
                content_hash = excluded.content_hash,
                raw_json = excluded.raw_json
            """,
            (
                meeting_id,
                int(meeting.get("DmbId") or list_record["UT_ID"]),
                meeting.get("MeetingNumber"),
                meeting.get("StartDate") or list_record["MO_START"],
                meeting.get("EndDate") or list_record.get("MO_SLUTT"),
                meeting.get("MeetingLocation") or list_record.get("MO_STED"),
                meeting.get("MeetingRoom") or list_record.get("MO_ROM"),
                meeting.get("Database") or list_record.get("Database"),
                now,
                now,
                content_hash,
                json.dumps(meeting, ensure_ascii=False),
            ),
        )

    def replace_cases(
        self, meeting_id: int, cases: Sequence[dict[str, Any]], now: str
    ) -> None:
        incoming_ids = {
            int(case["Id"])
            for case in cases
            if case.get("Id") is not None
        }
        if incoming_ids:
            placeholders = ",".join("?" for _ in incoming_ids)
            removed = self._rows(
                f"SELECT id FROM cases WHERE meeting_id = ? "
                f"AND id NOT IN ({placeholders})",
                (meeting_id, *incoming_ids),
            )
            self._connection.execute(
                f"DELETE FROM cases WHERE meeting_id = ? AND id NOT IN ({placeholders})",
                (meeting_id, *incoming_ids),
            )
        else:
            removed = self._rows(
                "SELECT id FROM cases WHERE meeting_id = ?", (meeting_id,)
            )
            self._connection.execute(
                "DELETE FROM cases WHERE meeting_id = ?", (meeting_id,)
            )
        for removed_case in removed:
            self._record_change(
                "case",
                int(removed_case["id"]),
                "removed_from_meeting",
                str(meeting_id),
                None,
                now,
            )

        for case in cases:
            case_id = case.get("Id")
            if case_id is None:
                continue
            case_type = case.get("MeetingCaseTypeId")
            sequence = case.get("SequenceNumber")
            year = case.get("Year")
            case_number = (
                f"{case_type} {sequence}/{year}"
                if case_type and sequence is not None and year is not None
                else None
            )
            self.upsert_case(
                case,
                meeting_id,
                case_number,
                now,
            )

    def upsert_case(
        self,
        case: dict[str, Any],
        meeting_id: int,
        case_number: str | None,
        now: str,
    ) -> None:
        case_json = json.dumps(case, ensure_ascii=False, sort_keys=True)
        source_hash = self._hash_json(case_json)
        old = self._connection.execute(
            "SELECT source_hash FROM cases WHERE id = ?", (int(case["Id"]),)
        ).fetchone()
        if old and old["source_hash"] != source_hash:
            self._connection.execute(
                """
                INSERT INTO changes(
                    entity_type, entity_id, field_name, old_value, new_value, detected_at
                ) VALUES ('case', ?, 'source', ?, ?, ?)
                """,
                (
                    int(case["Id"]),
                    old["source_hash"],
                    source_hash,
                    now,
                ),
            )
        self._connection.execute(
            """
            INSERT INTO cases(
                id, meeting_id, sequence_number, case_year, case_type, case_number,
                title, protocol_published, protocol_restricted, sort_order,
                source_hash, raw_json, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                meeting_id = excluded.meeting_id,
                sequence_number = excluded.sequence_number,
                case_year = excluded.case_year,
                case_type = excluded.case_type,
                case_number = excluded.case_number,
                title = excluded.title,
                protocol_published = excluded.protocol_published,
                protocol_restricted = excluded.protocol_restricted,
                sort_order = excluded.sort_order,
                source_hash = excluded.source_hash,
                raw_json = excluded.raw_json,
                updated_at = excluded.updated_at
            """,
            (
                int(case["Id"]),
                meeting_id,
                case.get("SequenceNumber"),
                case.get("Year"),
                case.get("MeetingCaseTypeId"),
                case_number,
                case.get("Title") or "[Tittel er ikke offentlig]",
                int(bool(case.get("ProtocolPublished"))),
                int(bool(case.get("ProtocolRestricted"))),
                case.get("SortOrder"),
                source_hash,
                case_json,
                now,
            ),
        )

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def list_boards(self) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT id, name, short_code FROM boards ORDER BY name"
        )

    def list_meetings(
        self,
        *,
        board_id: int | None = None,
        query: str | None = None,
        upcoming_only: bool = True,
        now: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if board_id is not None:
            clauses.append("m.board_id = ?")
            params.append(board_id)
        if query:
            clauses.append(
                "(b.name LIKE ? OR EXISTS ("
                "SELECT 1 FROM cases c WHERE c.meeting_id = m.id AND "
                "(c.title LIKE ? OR c.case_number LIKE ?)))"
            )
            like = f"%{query}%"
            params.extend((like, like, like))
        if upcoming_only:
            clauses.append("m.start_at >= ?")
            params.append(now or datetime.now().astimezone().isoformat())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._rows(
            f"""
            SELECT m.id, m.board_id, b.name AS board_name, b.short_code,
                   m.number, m.start_at, m.end_at, m.place, m.room,
                   m.last_synced_at, m.database_id,
                   (SELECT COUNT(*) FROM cases c WHERE c.meeting_id = m.id) AS case_count
            FROM meetings m
            JOIN boards b ON b.id = m.board_id
            {where}
            ORDER BY m.start_at
            """,
            params,
        )

    def get_meeting(self, meeting_id: int) -> dict[str, Any] | None:
        rows = self._rows(
            """
            SELECT m.id, m.board_id, b.name AS board_name, b.short_code,
                   m.number, m.start_at, m.end_at, m.place, m.room,
                   m.last_synced_at, m.database_id
            FROM meetings m
            JOIN boards b ON b.id = m.board_id
            WHERE m.id = ?
            """,
            (meeting_id,),
        )
        return rows[0] if rows else None

    def get_meeting_raw(self, meeting_id: int) -> dict[str, Any] | None:
        row = self._connection.execute(
            "SELECT raw_json FROM meetings WHERE id = ?", (meeting_id,)
        ).fetchone()
        return json.loads(row["raw_json"]) if row else None

    def get_cases(self, meeting_id: int) -> list[dict[str, Any]]:
        cases = self._rows(
            """
            SELECT id, meeting_id, sequence_number, case_year, case_type,
                   case_number, title, protocol_published, protocol_restricted,
                   sort_order, updated_at
            FROM cases
            WHERE meeting_id = ?
            ORDER BY sort_order, sequence_number, id
            """,
            (meeting_id,),
        )
        meeting = self.get_meeting_raw(meeting_id)
        meeting_documents = (
            meeting.get("MeetingDocuments") if meeting else None
        )
        protocol_published = isinstance(meeting_documents, list) and any(
            isinstance(document, dict)
            and document.get("DmbDocumentTypeId") == "MP"
            and not document.get("IsRestricted")
            for document in meeting_documents
        )
        if protocol_published:
            for case in cases:
                case["protocol_published"] = 1
        return cases

    def get_changes(self, meeting_id: int) -> list[dict[str, Any]]:
        return self._rows(
            """
            SELECT ch.id, ch.entity_type, ch.entity_id, ch.field_name,
                   ch.old_value, ch.new_value, ch.detected_at,
                   c.title, c.case_number
            FROM changes ch
            LEFT JOIN cases c
              ON ch.entity_type = 'case' AND c.id = ch.entity_id
            WHERE (ch.entity_type = 'meeting' AND ch.entity_id = ?)
               OR (ch.entity_type = 'case' AND (
                   c.meeting_id = ? OR (
                       ch.field_name = 'removed_from_meeting'
                       AND ch.old_value = ?
                   )
               ))
            ORDER BY ch.id DESC
            """,
            (meeting_id, meeting_id, str(meeting_id)),
        )

    def save_document(
        self,
        *,
        document_id: int,
        case_id: int | None,
        meeting_id: int | None,
        title: str,
        document_type: str | None,
        mime_type: str | None,
        is_main: bool,
        source_url: str,
        content_hash: str,
        chunks: Sequence[tuple[int, int | None, int | None, str]],
        now: str,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO documents(
                id, case_id, meeting_id, title, document_type, mime_type,
                is_main, is_restricted, source_url, content_hash, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                case_id = excluded.case_id,
                meeting_id = excluded.meeting_id,
                title = excluded.title,
                document_type = excluded.document_type,
                mime_type = excluded.mime_type,
                is_main = excluded.is_main,
                source_url = excluded.source_url,
                content_hash = excluded.content_hash,
                updated_at = excluded.updated_at
            """,
            (
                document_id,
                case_id,
                meeting_id,
                title,
                document_type,
                mime_type,
                int(is_main),
                source_url,
                content_hash,
                now,
            ),
        )
        self._connection.execute(
            "DELETE FROM document_chunks WHERE document_id = ?", (document_id,)
        )
        self._connection.executemany(
            """
            INSERT INTO document_chunks(
                document_id, chunk_index, page_start, page_end, text
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                (document_id, index, page_start, page_end, text)
                for index, page_start, page_end, text in chunks
            ),
        )

    def get_case_text_context(self, meeting_id: int) -> list[dict[str, Any]]:
        return self._rows(
            """
            SELECT c.id AS case_id, c.case_number, c.title AS case_title,
                   c.protocol_published,
                   d.id AS document_id, d.title AS document_title, d.source_url,
                   dc.page_start, dc.page_end, dc.text
            FROM cases c
            LEFT JOIN documents d ON d.case_id = c.id
            LEFT JOIN document_chunks dc ON dc.document_id = d.id
            WHERE c.meeting_id = ? AND c.protocol_restricted = 0
            ORDER BY c.sort_order, c.sequence_number, c.id, d.id, dc.chunk_index
            """,
            (meeting_id,),
        )

    def get_meeting_text_context(self, meeting_id: int) -> list[dict[str, Any]]:
        return self._rows(
            """
            SELECT d.id AS document_id, d.title AS document_title, d.source_url,
                   d.document_type, dc.page_start, dc.page_end, dc.text
            FROM documents d
            JOIN document_chunks dc ON dc.document_id = d.id
            WHERE d.meeting_id = ? AND d.case_id IS NULL
            ORDER BY d.id, dc.chunk_index
            """,
            (meeting_id,),
        )

    def get_document_hashes(self, meeting_id: int) -> list[str]:
        rows = self._rows(
            """
            SELECT d.content_hash
            FROM documents d
            LEFT JOIN cases c ON c.id = d.case_id
            WHERE d.meeting_id = ? OR c.meeting_id = ?
            ORDER BY d.id
            """,
            (meeting_id, meeting_id),
        )
        return [str(row["content_hash"]) for row in rows]

    def save_summary(
        self,
        *,
        meeting_id: int,
        model: str,
        prompt_version: str,
        source_hash: str,
        summary: dict[str, Any],
        now: str,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO summaries(
                meeting_id, model, prompt_version, source_hash, summary_json,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                meeting_id,
                model,
                prompt_version,
                source_hash,
                json.dumps(summary, ensure_ascii=False),
                now,
            ),
        )

    def get_latest_summary(self, meeting_id: int) -> dict[str, Any] | None:
        rows = self._rows(
            """
            SELECT id, model, prompt_version, source_hash, summary_json, created_at
            FROM summaries
            WHERE meeting_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (meeting_id,),
        )
        if not rows:
            return None
        row = rows[0]
        row["summary"] = json.loads(row.pop("summary_json"))
        return row

    def list_topics(self) -> list[dict[str, Any]]:
        return self._rows(
            """
            SELECT t.id, t.name, t.query, t.board_id, b.name AS board_name
            FROM followed_topics t
            LEFT JOIN boards b ON b.id = t.board_id
            ORDER BY t.name
            """
        )

    def add_topic(
        self, name: str, query: str, board_id: int | None
    ) -> int:
        cursor = self._connection.execute(
            """
            INSERT INTO followed_topics(name, query, board_id)
            VALUES (?, ?, ?)
            """,
            (name, query, board_id),
        )
        self._connection.commit()
        if cursor.lastrowid is None:
            raise RuntimeError("SQLite returnerte ikke ID for temaet")
        return int(cursor.lastrowid)

    def begin_sync(self, year: int, started_at: str) -> int:
        cursor = self._connection.execute(
            """
            INSERT INTO sync_log(started_at, year, status)
            VALUES (?, ?, 'running')
            """,
            (started_at, year),
        )
        self._connection.commit()
        if cursor.lastrowid is None:
            raise RuntimeError("SQLite returnerte ikke ID for synkroniseringen")
        return int(cursor.lastrowid)

    def finish_sync(
        self, sync_id: int, completed_at: str, status: str, message: str | None
    ) -> None:
        self._connection.execute(
            """
            UPDATE sync_log
            SET completed_at = ?, status = ?, message = ?
            WHERE id = ?
            """,
            (completed_at, status, message, sync_id),
        )
        self._connection.commit()

    def _rows(
        self, query: str, params: Sequence[Any] = ()
    ) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self._connection.execute(query, params).fetchall()
        ]

    def _record_change(
        self,
        entity_type: str,
        entity_id: int,
        field_name: str,
        old_value: str | None,
        new_value: str | None,
        detected_at: str,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO changes(
                entity_type, entity_id, field_name, old_value, new_value, detected_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                entity_type,
                entity_id,
                field_name,
                old_value,
                new_value,
                detected_at,
            ),
        )

    @staticmethod
    def _hash_json(value: str) -> str:
        import hashlib

        return hashlib.sha256(value.encode("utf-8")).hexdigest()

