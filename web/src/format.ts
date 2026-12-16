const dateFormatter = new Intl.DateTimeFormat("nb-NO", {
  weekday: "short",
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Oslo",
});

const timeFormatter = new Intl.DateTimeFormat("nb-NO", {
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: "Europe/Oslo",
});

export function formatMeetingDate(value: string): string {
  const parsed = new Date(value);
  return dateFormatter.format(parsed);
}

export function formatMeetingTime(value: string): string {
  return timeFormatter.format(new Date(value));
}

export function isPast(value: string): boolean {
  return new Date(value).getTime() < Date.now();
}

