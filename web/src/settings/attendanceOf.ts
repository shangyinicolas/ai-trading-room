import type { AttendanceOut, KindAttendanceOut } from "../api/types.gen";

/** In every meeting, called in when needed, in the background, or never. */
export type AttendanceMode = "always" | "on_call" | "background" | "never";

export interface RoleAttendance {
  mode: AttendanceMode;
  /** Only a bench role's attendance can change (through pins). */
  editable: boolean;
  /** Pinned in some of its kinds but not all. */
  mixed: boolean;
  /** The meeting kinds where the role sits on the bench. */
  benchKinds: string[];
}

/** How a role takes part in meetings, from the attendance and stage data. */
export function attendanceOf(
  role: { id: string; kind: string },
  attendance: AttendanceOut,
  meetings: Record<string, string[]>,
): RoleAttendance {
  const fixed = (mode: AttendanceMode): RoleAttendance => ({
    mode,
    editable: false,
    mixed: false,
    benchKinds: [],
  });
  if (attendance.core.includes(role.id)) return fixed("always");
  const kinds = attendance.kinds.filter((k) =>
    k.bench.some((b) => b.id === role.id),
  );
  if (kinds.length > 0) {
    const pinned = kinds.filter((k) => k.pins.includes(role.id)).length;
    return {
      mode: pinned === kinds.length ? "always" : "on_call",
      editable: true,
      mixed: pinned > 0 && pinned < kinds.length,
      benchKinds: kinds.map((k) => k.kind),
    };
  }
  const inStage = Object.values(meetings).some((ids) => ids.includes(role.id));
  if (!inStage) return fixed("never");
  return fixed(role.kind === "code" ? "background" : "always");
}

/** The kind's pins with the role pinned or not; a debate role brings its whole
 * group, as the backend pins debate groups as a whole. */
export function pinsFor(
  kind: KindAttendanceOut,
  roleId: string,
  on: boolean,
): string[] {
  const role = kind.bench.find((b) => b.id === roleId);
  if (!role) return kind.pins;
  const members = role.group
    ? kind.bench
        .filter((b) => b.group && b.stage === role.stage)
        .map((b) => b.id)
    : [roleId];
  const next = on
    ? new Set([...kind.pins, ...members])
    : new Set(kind.pins.filter((id) => !members.includes(id)));
  return kind.bench.map((b) => b.id).filter((id) => next.has(id));
}
