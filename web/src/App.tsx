import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Bell,
  CalendarDays,
  ChevronRight,
  ExternalLink,
  FileText,
  MapPin,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from "lucide-react";

import {
  getBoards,
  getMeeting,
  getMeetings,
  getReminders,
  syncMeetings,
} from "./api";
import { formatMeetingDate, formatMeetingTime, isPast } from "./format";
import type { Board, Meeting, MeetingDetails, SyncResult } from "./types";

const DEFAULT_YEAR = 2027;
const PREFERRED_BOARDS = new Set(["Formannskapet", "Kommunestyret"]);

function App() {
  const [boards, setBoards] = useState<Board[]>([]);
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [selectedBoardId, setSelectedBoardId] = useState<number | null>(null);
  const [selectedYear, setSelectedYear] = useState(DEFAULT_YEAR);
  const [query, setQuery] = useState("");
  const [includePast, setIncludePast] = useState(false);
  const [activeMeetingId, setActiveMeetingId] = useState<number | null>(null);
  const [activeMeeting, setActiveMeeting] = useState<MeetingDetails | null>(null);
  const [reminders, setReminders] = useState<Meeting[]>([]);
  const [showReminder, setShowReminder] = useState(true);
  const [syncResult, setSyncResult] = useState<SyncResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [detailsLoading, setDetailsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reloadLocalData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextBoards, nextMeetings, nextReminders] = await Promise.all([
        getBoards(),
        getMeetings({
          boardId: selectedBoardId,
          query,
          includePast,
        }),
        getReminders(),
      ]);
      setBoards(nextBoards);
      setMeetings(nextMeetings);
      setReminders(nextReminders);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Kunne ikke laste data");
    } finally {
      setLoading(false);
    }
  }, [includePast, query, selectedBoardId]);

  useEffect(() => {
    void reloadLocalData();
  }, [reloadLocalData]);

  useEffect(() => {
    if (activeMeetingId === null) {
      setActiveMeeting(null);
      return;
    }
    setDetailsLoading(true);
    getMeeting(activeMeetingId)
      .then(setActiveMeeting)
      .catch((cause: unknown) => {
        setError(cause instanceof Error ? cause.message : "Kunne ikke laste møtet");
      })
      .finally(() => setDetailsLoading(false));
  }, [activeMeetingId]);

  const visibleMeetings = useMemo(
    () =>
      meetings.filter(
        (meeting) => new Date(meeting.start_at).getFullYear() === selectedYear,
      ),
    [meetings, selectedYear],
  );

  async function handleSync() {
    setLoading(true);
    setError(null);
    setSyncResult(null);
    const boardIds = selectedBoardId
      ? [selectedBoardId]
      : boards.length
        ? boards.filter((board) => PREFERRED_BOARDS.has(board.name)).map((board) => board.id)
        : null;
    try {
      const result = await syncMeetings(selectedYear, boardIds);
      setSyncResult(result);
      await reloadLocalData();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Oppdateringen feilet");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="hero">
        <div>
          <p className="eyebrow">Nesodden kommune</p>
          <h1>Kommune-saker</h1>
          <p className="subtitle">
            En lokal arbeidsflate for politiske møter, saker og AI-støttet
            forberedelse.
          </p>
        </div>
        <button
          className="primary-button"
          type="button"
          onClick={() => void handleSync()}
          disabled={loading}
        >
          <RefreshCw size={18} className={loading ? "spin" : ""} />
          {loading ? "Oppdaterer…" : "Oppdater møter"}
        </button>
      </header>

      <main>
        {showReminder && reminders.length > 0 && (
          <section className="reminder" aria-label="Kommende møte">
            <Bell size={20} />
            <div>
              <strong>
                {reminders.length === 1
                  ? "Et møte starter innen sju dager"
                  : `${reminders.length} møter starter innen sju dager`}
              </strong>
              <p>
                {reminders
                  .slice(0, 2)
                  .map(
                    (meeting) =>
                      `${meeting.board_name} ${formatMeetingDate(meeting.start_at)}`,
                  )
                  .join(" · ")}
              </p>
            </div>
            <button
              className="icon-button"
              type="button"
              aria-label="Lukk påminnelse"
              onClick={() => setShowReminder(false)}
            >
              <X size={18} />
            </button>
          </section>
        )}

        {error && (
          <div className="error-message" role="alert">
            {error}
          </div>
        )}
        {syncResult && (
          <div className="success-message" role="status">
            Oppdatert: {syncResult.imported} nye møter, {syncResult.updated}{" "}
            endrede og {syncResult.skipped} ikke innhentet.
          </div>
        )}

        <section className="toolbar" aria-label="Filtre">
          <label className="search-field">
            <Search size={18} />
            <span className="sr-only">Søk i møter og saker</span>
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Søk i møter og saker"
            />
          </label>
          <label>
            <span>Utvalg</span>
            <select
              value={selectedBoardId ?? ""}
              onChange={(event) =>
                setSelectedBoardId(
                  event.target.value ? Number(event.target.value) : null,
                )
              }
            >
              <option value="">Alle utvalg</option>
              {boards.map((board) => (
                <option value={board.id} key={board.id}>
                  {board.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>År</span>
            <select
              value={selectedYear}
              onChange={(event) => setSelectedYear(Number(event.target.value))}
            >
              {[2025, 2026, 2027, 2028].map((year) => (
                <option value={year} key={year}>
                  {year}
                </option>
              ))}
            </select>
          </label>
          <label className="check-filter">
            <input
              type="checkbox"
              checked={includePast}
              onChange={(event) => setIncludePast(event.target.checked)}
            />
            Vis allerede hentede, eldre møter
          </label>
        </section>

        <div className="content-grid">
          <section className="meeting-column">
            <div className="section-heading">
              <div>
                <p className="eyebrow">Kommende</p>
                <h2>Møter</h2>
              </div>
              <span className="count-pill">{visibleMeetings.length}</span>
            </div>

            {visibleMeetings.length === 0 ? (
              <div className="empty-state">
                <CalendarDays size={34} />
                <h3>Ingen lokale møter ennå</h3>
                <p>
                  Oppdateringen går først mot kommunens portal når du trykker
                  «Oppdater møter».
                </p>
              </div>
            ) : (
              <div className="meeting-list">
                {visibleMeetings.map((meeting) => (
                  <button
                    className={`meeting-card ${
                      activeMeetingId === meeting.id ? "selected" : ""
                    }`}
                    key={meeting.id}
                    type="button"
                    onClick={() => setActiveMeetingId(meeting.id)}
                  >
                    <div className="meeting-date">
                      <strong>{new Date(meeting.start_at).getDate()}</strong>
                      <span>
                        {new Intl.DateTimeFormat("nb-NO", {
                          month: "short",
                          timeZone: "Europe/Oslo",
                        }).format(new Date(meeting.start_at))}
                      </span>
                    </div>
                    <div className="meeting-copy">
                      <div className="meeting-title-row">
                        <h3>{meeting.board_name}</h3>
                        {isPast(meeting.start_at) && (
                          <span className="status-pill muted">Avholdt</span>
                        )}
                      </div>
                      <p>
                        {formatMeetingTime(meeting.start_at)}
                        {meeting.room ? ` · ${meeting.room}` : ""}
                      </p>
                      <p className="meeting-meta">
                        <FileText size={14} />
                        {meeting.case_count} saker
                      </p>
                    </div>
                    <ChevronRight size={20} />
                  </button>
                ))}
              </div>
            )}
          </section>

          <aside className="detail-column">
            {detailsLoading ? (
              <div className="empty-state">
                <RefreshCw className="spin" size={30} />
                <p>Laster møtet…</p>
              </div>
            ) : activeMeeting ? (
              <MeetingPanel meeting={activeMeeting} />
            ) : (
              <div className="empty-state tall">
                <FileText size={38} />
                <h3>Velg et møte</h3>
                <p>Saker, kilder, sammendrag og agentverktøy vises her.</p>
              </div>
            )}
          </aside>
        </div>
      </main>
    </div>
  );
}

function MeetingPanel({ meeting }: { meeting: MeetingDetails }) {
  return (
    <>
      <div className="detail-header">
        <p className="eyebrow">{meeting.board_name}</p>
        <h2>{formatMeetingDate(meeting.start_at)}</h2>
        <div className="detail-meta">
          <span>
            <CalendarDays size={15} />
            {formatMeetingTime(meeting.start_at)}
            {meeting.end_at ? `–${formatMeetingTime(meeting.end_at)}` : ""}
          </span>
          {(meeting.place || meeting.room) && (
            <span>
              <MapPin size={15} />
              {[meeting.place, meeting.room].filter(Boolean).join(", ")}
            </span>
          )}
        </div>
        <a
          className="source-link"
          href={meeting.source_url}
          target="_blank"
          rel="noreferrer"
        >
          Åpne i Elements <ExternalLink size={14} />
        </a>
      </div>

      <section className="agent-card">
        <div className="agent-icon">
          <Sparkles size={20} />
        </div>
        <div>
          <strong>Forbered med lokal AI</strong>
          <p>
            Sammendraget blir først generert når du starter analysen. Ingen
            innhold går til en ekstern modell.
          </p>
        </div>
        <button className="secondary-button" type="button" disabled>
          Kommer i fase 2
        </button>
      </section>

      <div className="section-heading compact">
        <h3>Saksoversikt</h3>
        <span className="count-pill">{meeting.cases.length}</span>
      </div>
      <div className="case-list">
        {meeting.cases.map((caseItem) => (
          <article className="case-card" key={caseItem.id}>
            <div className="case-number">{caseItem.case_number ?? "Sak"}</div>
            <h4>{caseItem.title}</h4>
            <div className="case-status">
              {caseItem.protocol_published ? (
                <span className="status-pill">Vedtak publisert</span>
              ) : (
                <span className="status-pill muted">Under behandling</span>
              )}
              {Boolean(caseItem.protocol_restricted) && (
                <span className="status-pill warning">Begrenset tilgang</span>
              )}
            </div>
          </article>
        ))}
      </div>
    </>
  );
}

export default App;

