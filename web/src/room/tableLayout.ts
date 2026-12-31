/**
 * The round table seen from above: every role of the meeting has a seat on
 * one circle. Zones (management, risk, trading, research, analysis, support)
 * each take a sector sized by how many roles they hold; management is
 * centred at the top. The plan depends only on the roster, so a seat never
 * moves during a meeting: a role arriving later sits in the seat kept for it.
 */
import { textWidth } from "../mind/radarLayout";
import { type Zone, zoneOf } from "../people/look";

/** Clockwise from the top. */
export const ZONE_ORDER: Zone[] = [
  "management",
  "risk",
  "trading",
  "research",
  "analysis",
  "support",
];

/** Known roles in their order within a zone; others follow by id. */
const ROLE_ORDER = [
  "execution",
  "manager",
  "portfolio_manager",
  "aggressive_risk",
  "neutral_risk",
  "conservative_risk",
  "trader",
  "research_manager",
  "bull_researcher",
  "bear_researcher",
  "sentiment_analyst",
  "news_analyst",
  "fundamentals_analyst",
  "technical_analyst",
];

export interface SeatAngle {
  id: string;
  zone: Zone;
  /** Degrees clockwise from the top. */
  angle: number;
}

export interface ZoneArc {
  zone: Zone;
  /** Degrees clockwise from the top; `to` > `from`. */
  from: number;
  to: number;
  count: number;
}

export interface TablePlan {
  seats: SeatAngle[];
  zones: ZoneArc[];
  /** Degrees between neighbouring seats. */
  step: number;
}

/** A role's zone at the table: execution sits with management. */
export function tableZone(id: string): Zone {
  return id === "execution" ? "management" : zoneOf(id);
}

function rank(id: string): number {
  const i = ROLE_ORDER.indexOf(id);
  return i < 0 ? ROLE_ORDER.length : i;
}

/** Seats for a roster, evenly spaced on the circle, grouped by zone. */
export function tablePlan(roster: string[]): TablePlan {
  const ids = [...new Set(roster)];
  const n = ids.length;
  if (n === 0) return { seats: [], zones: [], step: 0 };
  const step = 360 / n;
  const groups = ZONE_ORDER.map((zone) => ({
    zone,
    ids: ids
      .filter((id) => tableZone(id) === zone)
      .sort((a, b) => rank(a) - rank(b) || a.localeCompare(b)),
  })).filter((g) => g.ids.length > 0);
  const first = groups[0]?.ids.length ?? 1;
  const start = (-(first - 1) / 2) * step;
  const seats: SeatAngle[] = [];
  const zones: ZoneArc[] = [];
  let slot = 0;
  for (const g of groups) {
    const from = start + slot * step - step / 2;
    for (const id of g.ids) {
      seats.push({ id, zone: g.zone, angle: norm(start + slot * step) });
      slot += 1;
    }
    zones.push({
      zone: g.zone,
      from,
      to: from + g.ids.length * step,
      count: g.ids.length,
    });
  }
  return { seats, zones, step };
}

function norm(deg: number): number {
  const d = deg % 360;
  return d < 0 ? d + 360 : d;
}

export interface TableGeometry {
  w: number;
  h: number;
  cx: number;
  cy: number;
  /** Table rim. */
  rT: number;
  /** Seat circle. */
  rS: number;
  /** Outer range ring. */
  rOut: number;
  /** Name and second-line font sizes; the speaker's name is `fsBig`. */
  fs: number;
  fsBig: number;
  ss: number;
  /** Gap between seat marker and label. */
  gap: number;
}

export const DESKTOP: TableGeometry = {
  w: 900,
  h: 690,
  cx: 450,
  cy: 345,
  rT: 186,
  rS: 206,
  rOut: 316,
  fs: 13.5,
  fsBig: 15,
  ss: 10,
  gap: 15,
};

/** The desktop table on the narrowest canvas (740, 820 or 900 wide) that
 * still gives the fullest labels: long names need the width, short ones
 * keep the table large. */
export function desktopTable(
  plan: TablePlan,
  name: (id: string) => string,
  short: (id: string) => string,
  lines: { sub: string; speaking: string },
): { g: TableGeometry; density: Density } {
  const rank: Density[] = ["full", "names", "short"];
  let best: { g: TableGeometry; density: Density } | null = null;
  for (const w of [740, 820, 900]) {
    const g = { ...DESKTOP, w, cx: w / 2 };
    const density = pickDensity(g, plan, name, short, lines);
    if (!best || rank.indexOf(density) < rank.indexOf(best.density))
      best = { g, density };
    if (density === "full") break;
  }
  return best as { g: TableGeometry; density: Density };
}

export const PHONE_TABLE: TableGeometry = {
  w: 390,
  h: 330,
  cx: 195,
  cy: 165,
  rT: 106,
  rS: 120,
  rOut: 156,
  fs: 11.5,
  fsBig: 12.5,
  ss: 8.5,
  gap: 10,
};

export function point(
  g: TableGeometry,
  angle: number,
  r: number,
): [number, number] {
  const a = (angle * Math.PI) / 180;
  return [g.cx + r * Math.sin(a), g.cy - r * Math.cos(a)];
}

export type Anchor = "start" | "middle" | "end";

export interface SeatLabel {
  anchor: Anchor;
  /** Name baseline. */
  x: number;
  nameY: number;
  /** Second line baseline (speech count, waiting...). */
  subY: number;
  box: { l: number; t: number; r: number; b: number };
}

/** Where a seat's name (and second line) goes: outside the seat, centred
 * above or below near the top and bottom, else beside it. */
export function seatLabel(
  g: TableGeometry,
  angle: number,
  name: string,
  opts: { sub: string | null; speaking: boolean },
): SeatLabel {
  const [bx, by] = point(g, angle, g.rS);
  const a = (angle * Math.PI) / 180;
  const ux = Math.sin(a);
  const uy = -Math.cos(a);
  const fs = opts.speaking ? g.fsBig : g.fs;
  const gap = g.gap + (opts.speaking ? 10 : 0);
  const nameW = textWidth(name, fs);
  const subW = opts.sub ? textWidth(opts.sub, g.ss) : 0;
  const w = Math.max(nameW, subW);
  const lines = opts.sub ? fs + g.ss + 4 : fs;
  if (Math.abs(ux) < 0.12) {
    const x = bx;
    if (uy < 0) {
      const bottom = by - gap;
      const nameY = opts.sub ? bottom - g.ss - 4 : bottom;
      return {
        anchor: "middle",
        x,
        nameY,
        subY: bottom,
        box: { l: x - w / 2, r: x + w / 2, t: bottom - lines, b: bottom + 3 },
      };
    }
    const nameY = by + gap + fs - 2;
    const subY = nameY + g.ss + 4;
    return {
      anchor: "middle",
      x,
      nameY,
      subY,
      box: {
        l: x - w / 2,
        r: x + w / 2,
        t: nameY - fs + 1,
        b: (opts.sub ? subY : nameY) + 3,
      },
    };
  }
  const anchor: Anchor = ux > 0 ? "start" : "end";
  const free = bx + (ux > 0 ? gap : -gap);
  // A name a few pixels too wide moves towards its seat instead of being cut.
  const over = w - (ux > 0 ? g.w - free : free);
  const nudge = Math.min(Math.max(over, 0), g.gap / 2);
  const x = free + (ux > 0 ? -nudge : nudge);
  const nameY = opts.sub ? by - 1 : by + fs * 0.35;
  const subY = by + g.ss + 5;
  return {
    anchor,
    x,
    nameY,
    subY,
    box: {
      l: ux > 0 ? x : x - w,
      r: ux > 0 ? x + w : x,
      t: nameY - fs + 1,
      b: (opts.sub ? subY : nameY) + 3,
    },
  };
}

/** How much a crowded table shows per seat. */
export type Density = "full" | "names" | "short";

export function overlaps(a: SeatLabel["box"], b: SeatLabel["box"]): boolean {
  return a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;
}

/** The fullest density whose labels stay on the table's canvas and do not
 * overlap, whoever speaks: full
 * names with a second line, then full names alone, then short names (the
 * speaker keeps a full name). Above `maxFull` roles names are always short. */
export function pickDensity(
  g: TableGeometry,
  plan: TablePlan,
  name: (id: string) => string,
  short: (id: string) => string,
  opts: { sub: string; speaking: string; maxFull?: number },
): Density {
  const order: Density[] =
    plan.seats.length > (opts.maxFull ?? 20)
      ? ["short"]
      : ["full", "names", "short"];
  for (const d of order) {
    if (fits(g, plan, d, name, short, opts)) return d;
  }
  return "short";
}

function fits(
  g: TableGeometry,
  plan: TablePlan,
  d: Density,
  name: (id: string) => string,
  short: (id: string) => string,
  opts: { sub: string; speaking: string },
): boolean {
  const speakers = [null, ...plan.seats.map((s) => s.id)];
  for (const who of speakers) {
    const boxes = plan.seats.map(
      (s) => labelFor(g, s, d, who === s.id, name, short, opts).box,
    );
    for (const b of boxes)
      if (b.l < 0 || b.r > g.w || b.t < 0 || b.b > g.h) return false;
    for (let i = 0; i < boxes.length; i++)
      for (let j = i + 1; j < boxes.length; j++)
        if (
          overlaps(boxes[i] as SeatLabel["box"], boxes[j] as SeatLabel["box"])
        )
          return false;
  }
  return true;
}

/** The label a seat gets at a density: the speaker always has a full name;
 * second lines only at full density. */
export function labelFor(
  g: TableGeometry,
  seat: SeatAngle,
  d: Density,
  speaking: boolean,
  name: (id: string) => string,
  short: (id: string) => string,
  opts: { sub: string; speaking: string },
): SeatLabel {
  const text = speaking || d !== "short" ? name(seat.id) : short(seat.id);
  const sub = d !== "full" ? null : speaking ? opts.speaking : opts.sub;
  return seatLabel(g, seat.angle, text, { sub, speaking });
}
