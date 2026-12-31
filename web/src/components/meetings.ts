import type { MeetingOut } from "../api/types.gen";

export interface MeetingDay {
  /** New York trading date, YYYY-MM-DD. */
  day: string;
  meetings: MeetingOut[];
}

/** The New York date of a moment: meetings follow the US market day. */
export function newYorkDay(moment: Date): string {
  return moment.toLocaleDateString("en-CA", { timeZone: "America/New_York" });
}

/** Today's meetings, and earlier ones grouped by day; newest first throughout. */
export function splitMeetings(
  meetings: MeetingOut[],
  now: Date,
): { today: MeetingOut[]; earlier: MeetingDay[] } {
  const today = newYorkDay(now);
  const newestFirst = [...meetings].sort(
    (a, b) => Date.parse(b.started_at) - Date.parse(a.started_at),
  );
  const days = new Map<string, MeetingOut[]>();
  const current: MeetingOut[] = [];
  for (const meeting of newestFirst) {
    const day = newYorkDay(new Date(meeting.started_at));
    if (day === today) {
      current.push(meeting);
    } else {
      days.set(day, [...(days.get(day) ?? []), meeting]);
    }
  }
  return {
    today: current,
    earlier: [...days.entries()].map(([day, list]) => ({
      day,
      meetings: list,
    })),
  };
}
