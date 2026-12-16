export type Board = {
  id: number;
  name: string;
  short_code: string | null;
};

export type Meeting = {
  id: number;
  board_id: number;
  board_name: string;
  short_code: string | null;
  number: number | null;
  start_at: string;
  end_at: string | null;
  place: string | null;
  room: string | null;
  last_synced_at: string;
  database_id: string | null;
  case_count: number;
  source_url: string;
};

export type Case = {
  id: number;
  meeting_id: number;
  sequence_number: number | null;
  case_year: number | null;
  case_type: string | null;
  case_number: string | null;
  title: string;
  protocol_published: boolean | number;
  protocol_restricted: boolean | number;
  sort_order: number | null;
  updated_at: string;
};

export type MeetingDetails = Meeting & {
  cases: Case[];
};

export type SyncResult = {
  year: number;
  imported: number;
  updated: number;
  skipped: number;
  completed_at: string;
};

