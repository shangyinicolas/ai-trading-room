import type { Event } from "../api/types.gen";

const NOT_ROLES = new Set(["user", "system"]);

/** Everyone who gets a seat this meeting: the kind's roles, the bench and
 * anyone else who spoke. From the whole meeting, so seats never move. */
export function rosterOf(
  presence: { inRoom: string[]; waiting: string[] },
  events: Event[],
): string[] {
  const out = [...presence.inRoom, ...presence.waiting];
  for (const e of events)
    if (e.type === "speech" && !NOT_ROLES.has(e.sender)) out.push(e.sender);
  return [...new Set(out)].sort();
}

/** Speeches per role. */
export function speechCounts(events: Event[]): Map<string, number> {
  const out = new Map<string, number>();
  for (const e of events)
    if (e.type === "speech") out.set(e.sender, (out.get(e.sender) ?? 0) + 1);
  return out;
}

/** When each role was last called in, from INVITATION events. */
export function calledAt(events: Event[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const e of events) {
    if (e.type !== "invitation" || !Array.isArray(e.content.invited)) continue;
    for (const id of e.content.invited) out[String(id)] = e.at;
  }
  return out;
}

/** The latest data check: how many sources, how many late or missing. */
export function dataCheck(
  events: Event[],
): { sources: number; bad: number } | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e?.type !== "data_status" || !Array.isArray(e.content.items)) continue;
    const items = e.content.items as { state?: unknown }[];
    return {
      sources: items.length,
      bad: items.filter((x) => x.state === "stale" || x.state === "missing")
        .length,
    };
  }
  return null;
}

/** The latest speech by `who`. */
export function lastSpeech(events: Event[], who: string | null): Event | null {
  if (!who) return null;
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e?.type === "speech" && e.sender === who) return e;
  }
  return null;
}

/** 754 seconds as "12:34"; an hour or more as "1:02:34". */
export function duration(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const two = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${two(m)}:${two(sec)}` : `${two(m)}:${two(sec)}`;
}
