import { SECTORS, type Sector } from "./radarModel";

/** Angles are in degrees, clockwise from the positive x axis (SVG's y points
 * down); positions are relative to the centre of the disc. */
export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface LayoutRoleIn {
  id: string;
  sector: Sector;
  activity: number;
  claims: number;
  /** Size of the name tag, measured by the caller. */
  label: { w: number; h: number };
}

export interface LayoutSourceIn {
  id: string;
  calls: number;
  /** Role node id -> how much that role used the source. */
  users: [string, number][];
  /** Length of the name written along the dial, in px. */
  labelW: number;
}

export interface PlacedRole {
  x: number;
  y: number;
  angle: number;
  r: number;
  /** Half the diagonal of the diamond. */
  size: number;
  /** How far the claim dots reach from the blip. */
  spread: number;
  label: Box;
  /** The tag had to sit away from the blip: draw a leader to it. */
  leader: boolean;
}

export interface PlacedSource {
  angle: number;
  /** Degrees of dial the source's bar covers. */
  span: number;
}

export interface PlacedSector {
  sector: Sector;
  start: number;
  end: number;
}

export interface RadarLayout {
  R: number;
  /** Scale against the design size (disc radius 278). */
  k: number;
  core: number;
  sectors: PlacedSector[];
  roles: Map<string, PlacedRole>;
  sources: Map<string, PlacedSource>;
  /** Radius the source names are written at (top half; bottom half sits a
   * little further out so the letters stand on the same side). */
  dialText: number;
  /** Boxes of the sector names inside the rim, by sector. */
  sectorLabels: Map<Sector, { angle: number; box: Box }>;
}

const rad = (d: number) => (d * Math.PI) / 180;
const deg = (r: number) => (r * 180) / Math.PI;
const GOLDEN = Math.PI * (3 - Math.sqrt(5));

/** Rough width of `text` at `size` px: a glyph is a little over half as
 * wide as it is tall. Good enough to keep tags apart. */
export function textWidth(
  text: string,
  size: number,
  opts: { mono?: boolean; spacing?: number } = {},
): number {
  const glyph = size * (opts.mono ? 0.62 : 0.58) + (opts.spacing ?? 0);
  return [...text].length * glyph;
}

export function blipSize(claims: number, k: number): number {
  return Math.max(4, k * (5.5 + 0.75 * Math.sqrt(claims)));
}

export function blipSpread(claims: number, k: number): number {
  return claims > 0 ? k * (7 + 1.6 * Math.sqrt(claims)) : 0;
}

/** Offset of the j-th of n claim dots from its blip: a sunflower that fills
 * the ring between the diamond and `spread`. */
export function dotOffset(
  j: number,
  n: number,
  spread: number,
  k: number,
): { x: number; y: number } {
  const inner = 9 * k;
  const d = inner + spread * Math.sqrt((j + 0.5) / Math.max(1, n));
  const a = j * GOLDEN;
  return { x: Math.cos(a) * d, y: Math.sin(a) * d };
}

/** How many degrees of dial a source with `calls` tool calls covers. */
export function sourceSpan(calls: number): number {
  return Math.min(40, 6 + Math.sqrt(calls) * 3.2);
}

function overlaps(a: Box, b: Box, pad = 0): boolean {
  return (
    a.x < b.x + b.w + pad &&
    b.x < a.x + a.w + pad &&
    a.y < b.y + b.h + pad &&
    b.y < a.y + a.h + pad
  );
}

function boxHitsCircle(b: Box, cx: number, cy: number, r: number): boolean {
  const nx = Math.max(b.x, Math.min(cx, b.x + b.w));
  const ny = Math.max(b.y, Math.min(cy, b.y + b.h));
  return Math.hypot(nx - cx, ny - cy) < r;
}

function insideDisc(b: Box, r: number): boolean {
  return [
    [b.x, b.y],
    [b.x + b.w, b.y],
    [b.x, b.y + b.h],
    [b.x + b.w, b.y + b.h],
  ].every(([x = 0, y = 0]) => Math.hypot(x, y) <= r);
}

function norm360(a: number): number {
  return ((a % 360) + 360) % 360;
}

/** Sector spans: by number of roles, an empty sector keeping a sliver, the
 * whole turned so the analysts (usually the busiest) face left. */
function sectorSpans(roles: LayoutRoleIn[]): PlacedSector[] {
  const weight = (s: Sector) =>
    roles.filter((r) => r.sector === s).length + 0.8;
  const total = SECTORS.reduce((sum, s) => sum + weight(s), 0);
  const spans = SECTORS.map((s) => (weight(s) / total) * 360);
  const before = spans.slice(0, 4).reduce((a, b) => a + b, 0);
  let start = 180 - before - (spans[4] ?? 0) / 2;
  return SECTORS.map((sector, i) => {
    const span = spans[i] ?? 0;
    const out = { sector, start, end: start + span };
    start += span;
    return out;
  });
}

/** Where everything on the radar sits for a disc of radius `R`.
 * Roles take even slots in their sector; the busier a role (claims, tool
 * calls, speeches) the nearer the centre. Busy roles are placed first and
 * keep their spot; a role that would touch one already placed moves out,
 * then sideways within its slot. Name tags go beside their blip, else on
 * the other side, below or above, then further away with a leader; a tag
 * never covers another tag, a blip, the core or a sector name, and stays
 * inside the disc. Sources sit on the dial towards the roles that use them,
 * spread so no two names collide. Same input, same layout. */
export function radarLayout(
  rolesIn: LayoutRoleIn[],
  sourcesIn: LayoutSourceIn[],
  opts: { R: number; sectorLabelW?: (s: Sector) => number },
): RadarLayout {
  const { R } = opts;
  const k = R / 278;
  const core = 46 * k;
  const sectors = sectorSpans(rolesIn);

  const slot = new Map<string, { angle: number; width: number }>();
  for (const s of sectors) {
    const members = rolesIn.filter((r) => r.sector === s.sector);
    const width = (s.end - s.start) / Math.max(1, members.length);
    members.forEach((r, i) => {
      slot.set(r.id, { angle: s.start + width * (i + 0.5), width });
    });
  }

  const sectorLabels = new Map<Sector, { angle: number; box: Box }>();
  const sectorR = R - 13 * k;
  for (const s of sectors) {
    const w = opts.sectorLabelW?.(s.sector) ?? 0;
    if (w <= 0) continue;
    const half = deg(w / 2 / sectorR);
    const angle = s.end - half - 3;
    const x = Math.cos(rad(angle)) * sectorR;
    const y = Math.sin(rad(angle)) * sectorR;
    const size = Math.max(w, 12);
    sectorLabels.set(s.sector, {
      angle,
      box: { x: x - size / 2, y: y - size / 2, w: size, h: size },
    });
  }

  const most = Math.max(0, ...rolesIn.map((r) => r.activity));
  const order = [...rolesIn].sort(
    (a, b) => b.activity - a.activity || (a.id < b.id ? -1 : 1),
  );
  const placed: { id: string; x: number; y: number; reach: number }[] = [];
  const roles = new Map<string, PlacedRole>();
  for (const role of order) {
    const size = blipSize(role.claims, k);
    const spread = blipSpread(role.claims, k);
    const reach = Math.max(size + 4 * k, 9 * k + spread);
    const want =
      most > 0
        ? R * (0.36 + 0.52 * (1 - Math.sqrt(role.activity / most)))
        : R * 0.62;
    const lo = core + reach + 6 * k;
    const hi = R - reach - 4 * k;
    const start = Math.max(lo, Math.min(hi, want));
    const s = slot.get(role.id) ?? { angle: 0, width: 30 };
    const clear = (x: number, y: number) =>
      placed.every(
        (p) => Math.hypot(p.x - x, p.y - y) >= p.reach + reach + 2 * k,
      );
    const radii: number[] = [];
    for (let r = start; r <= hi; r += 2) radii.push(r);
    for (let r = start - 2; r >= lo; r -= 2) radii.push(r);
    const nudges = [0, 0.15, -0.15, 0.3, -0.3].map((f) => f * s.width);
    let spot = { angle: s.angle, r: start };
    search: for (const nudge of nudges)
      for (const r of radii) {
        const a = s.angle + nudge;
        if (clear(Math.cos(rad(a)) * r, Math.sin(rad(a)) * r)) {
          spot = { angle: a, r };
          break search;
        }
      }
    const x = Math.cos(rad(spot.angle)) * spot.r;
    const y = Math.sin(rad(spot.angle)) * spot.r;
    placed.push({ id: role.id, x, y, reach });
    roles.set(role.id, {
      x,
      y,
      angle: spot.angle,
      r: spot.r,
      size,
      spread,
      label: { x: 0, y: 0, w: 0, h: 0 },
      leader: false,
    });
  }

  // Tags: busy roles choose first.
  const taken: Box[] = [...sectorLabels.values()].map((s) => s.box);
  for (const role of order) {
    const p = roles.get(role.id);
    if (!p) continue;
    const { w, h } = role.label;
    const right = Math.cos(rad(p.angle)) >= 0;
    const near = p.size + 6 * k + 0.55 * p.spread;
    const candidates: { box: Box; far: boolean }[] = [];
    for (const [step, far] of [
      [1, false],
      [1.6, true],
      [2.3, true],
      [3.1, true],
    ] as const) {
      const d = near * step;
      const side = (toRight: boolean): Box => ({
        x: toRight ? p.x + d : p.x - d - w,
        y: p.y - h / 2,
        w,
        h,
      });
      candidates.push(
        { box: side(right), far },
        { box: side(!right), far },
        { box: { x: p.x - w / 2, y: p.y + d * 0.8, w, h }, far },
        { box: { x: p.x - w / 2, y: p.y - d * 0.8 - h, w, h }, far },
      );
    }
    const fits = (b: Box) =>
      insideDisc(b, R - 4 * k) &&
      !boxHitsCircle(b, 0, 0, core + 4 * k) &&
      taken.every((t) => !overlaps(b, t, 2)) &&
      placed.every(
        (q) =>
          !boxHitsCircle(
            b,
            q.x,
            q.y,
            q.id === role.id
              ? (roles.get(q.id)?.size ?? 0) + 3 * k
              : (roles.get(q.id)?.size ?? 0) + 4 * k,
          ),
      );
    const pick = candidates.find((c) => fits(c.box)) ?? candidates[0];
    if (!pick) continue;
    p.label = pick.box;
    p.leader = pick.far;
    taken.push(pick.box);
  }

  const dialText = R + 30 * k;
  const sources = new Map<string, PlacedSource>();
  const want = sourcesIn.map((s) => {
    let vx = 0;
    let vy = 0;
    for (const [roleId, weight] of s.users) {
      const p = roles.get(roleId);
      if (!p) continue;
      vx += Math.cos(rad(p.angle)) * weight;
      vy += Math.sin(rad(p.angle)) * weight;
    }
    const firm = Math.hypot(vx, vy) > 1e-6;
    const span = sourceSpan(s.calls);
    const half = Math.max(span, deg(s.labelW / dialText)) / 2 + 2;
    return {
      id: s.id,
      span,
      half,
      angle: firm ? norm360(deg(Math.atan2(vy, vx))) : null,
    };
  });
  // Unused sources go into the widest free stretch of dial, in order.
  const fixed = want.filter((s) => s.angle !== null) as {
    id: string;
    span: number;
    half: number;
    angle: number;
  }[];
  for (const s of want) {
    if (s.angle !== null) continue;
    const angles = fixed.map((f) => f.angle).sort((a, b) => a - b);
    let at = 270;
    if (angles.length > 0) {
      let best = -1;
      angles.forEach((a, i) => {
        const next = i + 1 < angles.length ? (angles[i + 1] ?? a) : a + 360;
        if (next - a > best) {
          best = next - a;
          at = norm360(a + (next - a) / 2);
        }
      });
    }
    fixed.push({ ...s, angle: at });
  }
  // Push neighbours apart until each name has its stretch of dial.
  for (let round = 0; round < 400 && fixed.length > 1; round++) {
    fixed.sort((a, b) => a.angle - b.angle || (a.id < b.id ? -1 : 1));
    let moved = false;
    for (let i = 0; i < fixed.length; i++) {
      const a = fixed[i];
      const b = fixed[(i + 1) % fixed.length];
      if (!a || !b || a === b) continue;
      const gap = norm360(b.angle - a.angle);
      const need = a.half + b.half;
      if (gap + 1e-6 < need) {
        const push = (need - gap) / 2 + 0.01;
        a.angle = norm360(a.angle - push);
        b.angle = norm360(b.angle + push);
        moved = true;
      }
    }
    if (!moved) break;
  }
  for (const s of fixed) sources.set(s.id, { angle: s.angle, span: s.span });

  return {
    R,
    k,
    core,
    sectors,
    roles,
    sources,
    dialText,
    sectorLabels,
  };
}
