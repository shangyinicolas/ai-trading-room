import type { AttendanceOut, Event, RolesOut } from "../api/types.gen";

export interface Presence {
  inRoom: string[];
  waiting: string[];
}

/** Who is in the meeting room. The kind's stage roles include the bench, whom
 * the manager only calls in when needed: they are in the room when pinned or
 * when the meeting shows them taking part (named in a STATUS event's `roles`,
 * or already speaking); otherwise they wait at the door. */
export function presence(args: {
  kindRoles: string[];
  bench: string[];
  pins: string[];
  events: Event[];
}): Presence {
  const benchIds = new Set(args.bench);
  const pinned = new Set(args.pins);
  const attended = new Set<string>();
  for (const e of args.events) {
    if (e.type === "status" && Array.isArray(e.content.roles)) {
      for (const id of e.content.roles) attended.add(String(id));
    } else if (e.type === "speech") {
      attended.add(e.sender);
    }
  }
  const present = (id: string) => pinned.has(id) || attended.has(id);
  const seated = args.kindRoles.filter((id) => !benchIds.has(id));
  for (const id of args.bench)
    if (present(id) && !seated.includes(id)) seated.push(id);
  return {
    inRoom: seated,
    waiting: args.bench.filter((id) => !present(id)),
  };
}

/** Who is in a given meeting, from the roles and attendance the API sends.
 * The kind's stage roles include the bench; a past meeting shows who took
 * part, not today's pins. `benchStage` is the stage each bench role is
 * called in at. */
export function meetingPresence(args: {
  kind: string | null;
  roles: RolesOut | null;
  attendance: AttendanceOut | null;
  live: boolean;
  events: Event[];
}): Presence & { benchStage: Record<string, string> } {
  const kindRoles = args.kind ? (args.roles?.meetings[args.kind] ?? []) : [];
  const kindAttendance = args.attendance?.kinds.find(
    (k) => k.kind === args.kind,
  );
  const bench = kindAttendance?.bench ?? [];
  return {
    ...presence({
      kindRoles,
      bench: bench.map((b) => b.id),
      pins: args.live ? (kindAttendance?.pins ?? []) : [],
      events: args.events,
    }),
    benchStage: Object.fromEntries(bench.map((b) => [b.id, b.stage])),
  };
}
