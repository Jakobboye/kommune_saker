import type {
  Board,
  Meeting,
  MeetingDetails,
  SyncResult,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });
  if (!response.ok) {
    let message = `Forespørselen feilet (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) {
        message = body.detail;
      }
    } catch {
      // Keep the HTTP status message when the server did not return JSON.
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function getBoards(): Promise<Board[]> {
  return request("api/boards");
}

export function getMeetings(options: {
  boardId: number | null;
  query: string;
  includePast: boolean;
}): Promise<Meeting[]> {
  const params = new URLSearchParams();
  if (options.boardId !== null) {
    params.set("board_id", String(options.boardId));
  }
  if (options.query.trim()) {
    params.set("q", options.query.trim());
  }
  if (options.includePast) {
    params.set("include_past", "true");
  }
  return request(`api/meetings?${params.toString()}`);
}

export function getMeeting(id: number): Promise<MeetingDetails> {
  return request(`api/meetings/${id}`);
}

export function getReminders(): Promise<Meeting[]> {
  return request("api/reminders");
}

export function syncMeetings(
  year: number,
  boardIds: number[] | null,
): Promise<SyncResult> {
  return request("api/sync", {
    method: "POST",
    body: JSON.stringify({ year, board_ids: boardIds }),
  });
}

