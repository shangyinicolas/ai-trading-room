import { textWidth } from "../mind/radarLayout";

export interface LayoutNodeIn {
  id: string;
  column: number;
  value: number;
  /** Label candidates, longest first; the first that fits is used. */
  labels: string[];
  /** Labels set in the mono face (data sources). */
  mono?: boolean;
  /** The decision card: it takes the card's place, not a bar's. */
  card?: boolean;
}

export interface LayoutLinkIn {
  /** Unique among the links; two links may join the same pair. */
  id: string;
  source: string;
  target: string;
  value: number;
}

export interface LayoutOpts {
  width: number;
  height: number;
  /** Phone: the river runs top to bottom. */
  vertical: boolean;
}

export interface PlacedNode {
  id: string;
  column: number;
  x: number;
  y: number;
  w: number;
  h: number;
  label: string;
  labelX: number;
  labelY: number;
  labelWidth: number;
  fontSize: number;
}

export interface PlacedLink {
  id: string;
  source: string;
  target: string;
  d: string;
}

export interface RiverLayout {
  /** Main-axis position of each column (x across, y down on a phone). */
  columns: number[];
  nodes: Map<string, PlacedNode>;
  links: PlacedLink[];
  /** The drawing's full size; more than asked for when it cannot fit. */
  width: number;
  height: number;
  /** Bar thickness along the flow. */
  thick: number;
}

const COLUMN_COUNT = 7;
const LAST = COLUMN_COUNT - 1;

/** Fixed geometry per orientation. */
export const GEOMETRY = {
  across: {
    left: 96,
    right: 24,
    top: 104,
    bottom: 20,
    thick: 12,
    gap: 14,
    min: 8,
    font: 13.5,
    monoFont: 12,
    labelBand: 22,
    cardWidth: 250,
    cardGapShare: 0.62,
    cardCross: 160,
  },
  down: {
    left: 16,
    right: 16,
    top: 62,
    rowGap: 168,
    cardGap: 116,
    cardHeight: 96,
    thick: 9,
    gap: 10,
    min: 22,
    font: 11.5,
    monoFont: 10.5,
    cardCross: 180,
  },
} as const;

/** The widest a river is drawn when few events have arrived: a stack of
 * at least this many units fills only part of the column. */
const SMALL_RIVER = 12;
const FILL = 0.62;

function clip(text: string, max: number, size: number, mono: boolean): string {
  if (textWidth(text, size, { mono }) <= max) return text;
  const chars = Array.from(text);
  while (chars.length > 1) {
    chars.pop();
    const cut = `${chars.join("")}…`;
    if (textWidth(cut, size, { mono }) <= max) return cut;
  }
  return "…";
}

function pickLabel(
  labels: string[],
  max: number,
  size: number,
  mono: boolean,
): string {
  for (const l of labels) if (textWidth(l, size, { mono }) <= max) return l;
  return clip(labels.at(-1) ?? "", max, size, mono);
}

/** One band: a ribbon from the sending bar's far side to the receiving
 * bar, `w0` wide where it leaves and `w1` where it arrives. */
export function ribbon(
  m0: number,
  a0: number,
  w0: number,
  m1: number,
  a1: number,
  w1: number,
  vertical: boolean,
): string {
  const mm = (m0 + m1) / 2;
  const r = (n: number) => Math.round(n * 10) / 10;
  if (!vertical)
    return `M${r(m0)},${r(a0)} C${r(mm)},${r(a0)} ${r(mm)},${r(a1)} ${r(m1)},${r(a1)} L${r(m1)},${r(a1 + w1)} C${r(mm)},${r(a1 + w1)} ${r(mm)},${r(a0 + w0)} ${r(m0)},${r(a0 + w0)}Z`;
  return `M${r(a0)},${r(m0)} C${r(a0)},${r(mm)} ${r(a1)},${r(mm)} ${r(a1)},${r(m1)} L${r(a1 + w1)},${r(m1)} C${r(a1 + w1)},${r(mm)} ${r(a0 + w0)},${r(mm)} ${r(a0 + w0)},${r(m0)}Z`;
}

interface Slot {
  node: LayoutNodeIn;
  /** Cross-axis start of the bar and its size along the cross axis. */
  cross: number;
  size: number;
  label: string;
  labelWidth: number;
  fontSize: number;
}

/** Where everything in the river goes: columns, bars, labels and bands.
 * Pure and deterministic; labels never overlap one another. */
export function riverLayout(
  nodesIn: LayoutNodeIn[],
  linksIn: LayoutLinkIn[],
  opts: LayoutOpts,
): RiverLayout {
  return opts.vertical
    ? layoutDown(nodesIn, linksIn, opts)
    : layoutAcross(nodesIn, linksIn, opts);
}

function byColumn(nodes: LayoutNodeIn[]): LayoutNodeIn[][] {
  const cols: LayoutNodeIn[][] = Array.from({ length: COLUMN_COUNT }, () => []);
  for (const n of nodes)
    if (!n.card && n.column >= 0 && n.column < LAST) cols[n.column]?.push(n);
  return cols;
}

/** The largest scale (px per unit) under which every column fits. */
function scaleFor(
  cols: LayoutNodeIn[][],
  avail: number,
  fixed: (col: LayoutNodeIn[]) => number,
): number {
  let k = Number.POSITIVE_INFINITY;
  let biggest = 0;
  for (const col of cols) {
    const sum = col.reduce((a, n) => a + n.value, 0);
    biggest = Math.max(biggest, sum);
    if (sum <= 0) continue;
    k = Math.min(k, (avail - fixed(col)) / sum);
  }
  const cap = (avail * FILL) / Math.max(SMALL_RIVER, biggest);
  return Math.max(0, Math.min(k, cap));
}

/** The span of the bands that pass over column `c` without stopping,
 * measured at their sending bars; bars in that column keep clear of it. */
function passing(
  c: number,
  nodes: LayoutNodeIn[],
  links: LayoutLinkIn[],
  slots: Map<string, Slot>,
): [number, number] | null {
  const column = new Map(nodes.map((n) => [n.id, n.column]));
  let edge: [number, number] | null = null;
  for (const l of links) {
    const from = column.get(l.source);
    const to = column.get(l.target);
    if (from === undefined || to === undefined || !(from < c && c < to))
      continue;
    const s = slots.get(l.source);
    if (s)
      edge = edge
        ? [Math.min(edge[0], s.cross), Math.max(edge[1], s.cross + s.size)]
        : [s.cross, s.cross + s.size];
  }
  return edge;
}

function layoutAcross(
  nodesIn: LayoutNodeIn[],
  linksIn: LayoutLinkIn[],
  opts: LayoutOpts,
): RiverLayout {
  const G = GEOMETRY.across;
  const cardMain = opts.width - G.right - G.cardWidth;
  const spacing = (cardMain - G.left) / (LAST - 1 + G.cardGapShare);
  const columns = Array.from({ length: COLUMN_COUNT }, (_, i) =>
    i === LAST ? cardMain : G.left + i * spacing,
  );
  const cross0 = G.top;
  const cross1 = opts.height - G.bottom;
  const avail = cross1 - cross0;
  const cols = byColumn(nodesIn);
  const k = scaleFor(
    cols,
    avail,
    (col) => col.length * (G.labelBand + G.min) + (col.length - 1) * G.gap,
  );

  const slots = new Map<string, Slot>();
  let bottom = cross1;
  cols.forEach((col, c) => {
    if (col.length === 0) return;
    const sizes = col.map((n) => G.min + n.value * k);
    const total =
      sizes.reduce((a, s) => a + s + G.labelBand, 0) + (col.length - 1) * G.gap;
    let p = total < avail ? cross0 + (avail - total) * 0.42 : cross0;
    const over = passing(c, nodesIn, linksIn, slots);
    if (over !== null) p = Math.max(p, over[1] + G.gap * 2);
    const labelMax =
      c === LAST - 1
        ? cardMain - (columns[c] ?? 0) - G.thick - 16
        : spacing - 16;
    col.forEach((n, i) => {
      const fontSize = n.mono ? G.monoFont : G.font;
      const label = pickLabel(n.labels, labelMax, fontSize, n.mono ?? false);
      const size = sizes[i] ?? G.min;
      slots.set(n.id, {
        node: n,
        cross: p + G.labelBand,
        size,
        label,
        labelWidth: textWidth(label, fontSize, { mono: n.mono ?? false }),
        fontSize,
      });
      p += G.labelBand + size + G.gap;
    });
    bottom = Math.max(bottom, p - G.gap + G.bottom);
  });

  const card = nodesIn.find((n) => n.card);
  if (card) {
    const size = Math.min(G.cardCross, avail * 0.45);
    const feeders = linksIn
      .filter((l) => l.target === card.id)
      .map((l) => slots.get(l.source))
      .filter((s): s is Slot => s !== undefined);
    const centre =
      feeders.length > 0
        ? feeders.reduce((a, s) => a + s.cross + s.size / 2, 0) / feeders.length
        : cross0 + avail / 2;
    const top = Math.min(cross1 - size, Math.max(cross0, centre - size / 2));
    slots.set(card.id, {
      node: card,
      cross: top,
      size,
      label: "",
      labelWidth: 0,
      fontSize: G.font,
    });
  }

  const nodes = new Map<string, PlacedNode>();
  for (const s of slots.values()) {
    const main = columns[s.node.column] ?? 0;
    nodes.set(s.node.id, {
      id: s.node.id,
      column: s.node.column,
      x: main,
      y: s.cross,
      w: s.node.card ? G.cardWidth : G.thick,
      h: s.size,
      label: s.label,
      labelX: main,
      labelY: s.cross - 7,
      labelWidth: s.labelWidth,
      fontSize: s.fontSize,
    });
  }
  return {
    columns,
    nodes,
    links: bands(slots, linksIn, columns, G.thick, false),
    width: opts.width,
    height: Math.max(opts.height, Math.round(bottom)),
    thick: G.thick,
  };
}

function layoutDown(
  nodesIn: LayoutNodeIn[],
  linksIn: LayoutLinkIn[],
  opts: LayoutOpts,
): RiverLayout {
  const G = GEOMETRY.down;
  const columns = Array.from({ length: COLUMN_COUNT }, (_, i) =>
    i === LAST
      ? G.top + (LAST - 1) * G.rowGap + G.cardGap
      : G.top + i * G.rowGap,
  );
  const cross0 = G.left;
  const avail = opts.width - G.left - G.right;
  const cols = byColumn(nodesIn);
  const widths = new Map<string, { label: string; w: number; font: number }>();
  for (const n of nodesIn) {
    if (n.card) continue;
    const font = n.mono ? G.monoFont : G.font;
    const label = n.labels.at(-1) ?? "";
    widths.set(n.id, {
      label,
      w: textWidth(label, font, { mono: n.mono ?? false }),
      font,
    });
  }
  const need = (col: LayoutNodeIn[], k: number) =>
    col.reduce(
      (a, n) => a + Math.max(G.min + n.value * k, widths.get(n.id)?.w ?? 0),
      0,
    ) +
    (col.length - 1) * G.gap;
  // Labels set a floor under each slot, so the scale is found by halving.
  let biggest = 0;
  for (const col of cols)
    biggest = Math.max(
      biggest,
      col.reduce((a, n) => a + n.value, 0),
    );
  let lo = 0;
  let hi = (avail * FILL) / Math.max(SMALL_RIVER, biggest);
  if (cols.every((col) => need(col, hi) <= avail)) lo = hi;
  else
    for (let i = 0; i < 40; i++) {
      const mid = (lo + hi) / 2;
      if (cols.every((col) => need(col, mid) <= avail)) lo = mid;
      else hi = mid;
    }
  const k = lo;

  const slots = new Map<string, Slot>();
  let right = opts.width;
  cols.forEach((col, c) => {
    if (col.length === 0) return;
    const total = need(col, k);
    let p = total < avail ? cross0 + (avail - total) / 2 : cross0;
    const over = passing(c, nodesIn, linksIn, slots);
    // Bands that pass over the row keep a lane of their own: bars go
    // either side of it.
    const lane =
      over !== null && p < over[1] && p + total > over[0] ? over : null;
    // As many bars as fit go left of the lane, ending at it; the rest
    // start right after it.
    let leftCount = 0;
    if (lane) {
      const slotOf = (n: LayoutNodeIn) =>
        Math.max(G.min + n.value * k, widths.get(n.id)?.w ?? 0);
      let used = 0;
      for (const n of col) {
        const next = used + slotOf(n) + (leftCount > 0 ? G.gap : 0);
        if (cross0 + next > lane[0] - G.gap) break;
        used = next;
        leftCount += 1;
      }
      p = lane[0] - G.gap - used;
      if (leftCount === 0) p = lane[1] + G.gap;
    }
    let placed = 0;
    for (const n of col) {
      const lw = widths.get(n.id) ?? { label: "", w: 0, font: G.font };
      const size = G.min + n.value * k;
      if (lane && placed === leftCount && leftCount > 0) p = lane[1] + G.gap;
      placed += 1;
      slots.set(n.id, {
        node: n,
        cross: p,
        size,
        label: lw.label,
        labelWidth: lw.w,
        fontSize: lw.font,
      });
      p += Math.max(size, lw.w) + G.gap;
    }
    right = Math.max(right, p - G.gap + G.right);
  });

  const card = nodesIn.find((n) => n.card);
  if (card) {
    const size = Math.min(G.cardCross, avail * 0.5);
    slots.set(card.id, {
      node: card,
      cross: cross0 + (avail - size) / 2,
      size,
      label: "",
      labelWidth: 0,
      fontSize: G.font,
    });
  }

  const nodes = new Map<string, PlacedNode>();
  for (const s of slots.values()) {
    const main = columns[s.node.column] ?? 0;
    nodes.set(s.node.id, {
      id: s.node.id,
      column: s.node.column,
      x: s.cross,
      y: main,
      w: s.size,
      h: s.node.card ? G.cardHeight : G.thick,
      label: s.label,
      labelX: s.cross,
      labelY: main - 6,
      labelWidth: s.labelWidth,
      fontSize: s.fontSize,
    });
  }
  return {
    columns,
    nodes,
    links: bands(slots, linksIn, columns, G.thick, true),
    width: Math.round(right),
    height: (columns[LAST] ?? 0) + G.cardHeight + 16,
    thick: G.thick,
  };
}

/** The bands, stacked on each bar in the order of the bars at their other
 * end so they cross as little as can be. A band's share of a bar is its
 * share of that bar's bands, so a band can taper when one side counts
 * claims and the other calls. */
function bands(
  slots: Map<string, Slot>,
  linksIn: LayoutLinkIn[],
  columns: number[],
  thick: number,
  vertical: boolean,
): PlacedLink[] {
  const live = linksIn.filter(
    (l) => l.value > 0 && slots.has(l.source) && slots.has(l.target),
  );
  const centre = (id: string) => {
    const s = slots.get(id);
    return s ? s.cross + s.size / 2 : 0;
  };
  const start = new Map<LayoutLinkIn, [number, number]>();
  const end = new Map<LayoutLinkIn, [number, number]>();
  for (const [id, s] of slots) {
    const outs = live
      .filter((l) => l.source === id)
      .sort(
        (a, b) =>
          centre(a.target) - centre(b.target) ||
          (a.target < b.target ? -1 : a.target > b.target ? 1 : 0),
      );
    const outSum = outs.reduce((a, l) => a + l.value, 0);
    let o = s.cross;
    for (const l of outs) {
      const w = (l.value / outSum) * s.size;
      start.set(l, [o, w]);
      o += w;
    }
    const ins = live
      .filter((l) => l.target === id)
      .sort(
        (a, b) =>
          centre(a.source) - centre(b.source) ||
          (a.source < b.source ? -1 : a.source > b.source ? 1 : 0),
      );
    const inSum = ins.reduce((a, l) => a + l.value, 0);
    let i = s.cross;
    for (const l of ins) {
      const w = (l.value / inSum) * s.size;
      end.set(l, [i, w]);
      i += w;
    }
  }
  return live.map((l) => {
    const src = slots.get(l.source);
    const tgt = slots.get(l.target);
    const [a0, w0] = start.get(l) ?? [0, 0];
    const [a1, w1] = end.get(l) ?? [0, 0];
    const m0 = (columns[src?.node.column ?? 0] ?? 0) + thick;
    const m1 = columns[tgt?.node.column ?? 0] ?? 0;
    return {
      id: l.id,
      source: l.source,
      target: l.target,
      d: ribbon(m0, a0, w0, m1, a1, w1, vertical),
    };
  });
}

/** The box a node's label takes, for overlap checks. */
export function labelBox(n: PlacedNode): {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
} {
  return {
    x0: n.labelX,
    y0: n.labelY - n.fontSize,
    x1: n.labelX + n.labelWidth,
    y1: n.labelY + 3,
  };
}
