import type { Event } from "../api/types.gen";
import { zoneOf } from "../people/look";

/** The river's columns, left to right in meeting order: data sources,
 * analysts, the research debate, the trader, the risk debate, the portfolio
 * manager and the decision. */
export const COLUMNS = [
  "sources",
  "analysts",
  "research",
  "trading",
  "risk",
  "portfolio",
  "decision",
] as const;
export const DECISION_COLUMN = COLUMNS.length - 1;

export type Stance = "bullish" | "bearish" | "neutral";
/** A band's colour: a stance, or data drawn from a source. */
export type Tone = Stance | "data";
export type Stances = Record<Stance, number>;

/** Why a band is as wide as it is:
 * calls: tool calls from the role to the source;
 * stance: the sending role's claims of that stance, routed by stance;
 * decision: the sending role's speeches and decisions, coloured by its rating;
 * speech: the sending role's speeches (no structured link exists). */
export type Basis = "calls" | "stance" | "decision" | "speech";

export interface RiverNode {
  id: string;
  kind: "role" | "source" | "decision";
  column: number;
  /** What the node's height shows: a role's claims, else its speeches and
   * decisions; a source's calls; 1 for the decision. */
  value: number;
  roleId?: string;
  /** On a source: its server name. */
  source?: string;
  claims: Stances;
  speeches: number;
  calls: number;
  decisions: number;
}

export interface RiverLink {
  /** Unique: the pair and the tone. */
  id: string;
  source: string;
  target: string;
  value: number;
  tone: Tone;
  basis: Basis;
}

export interface RiverDecision {
  rating: string;
  /** Fraction of equity as a decimal string. */
  weight: string;
  by: string;
  tone: Stance;
}

export interface RiverModel {
  symbol: string;
  nodes: RiverNode[];
  links: RiverLink[];
  decision: RiverDecision | null;
  /** Every claim on the symbol by stance. */
  totals: Stances;
  /** The moderator: its speeches on the symbol and the columns where it
   * spoke (the end column of the stage it spoke in). */
  moderator: { speeches: number; columns: number[] };
  /** Columns whose stage the meeting skipped for this symbol. */
  skipped: number[];
  /** The execution role's last word on the order, if any. */
  order: { status: string; reason: string } | null;
}

const ROLE_COLUMN: Record<string, number> = {
  bull_researcher: 2,
  research_manager: 2,
  bear_researcher: 2,
  trader: 3,
  aggressive_risk: 4,
  neutral_risk: 4,
  conservative_risk: 4,
  portfolio_manager: 5,
};

const STAGE_COLUMN: Record<string, number> = {
  analysts: 1,
  debate: 2,
  research_manager: 2,
  trader: 3,
  risk_debate: 4,
  portfolio_manager: 5,
};

/** Fixed order inside a column; others follow in order of appearance. */
const ROLE_ORDER = [
  "technical_analyst",
  "fundamentals_analyst",
  "news_analyst",
  "sentiment_analyst",
  "bull_researcher",
  "research_manager",
  "bear_researcher",
  "trader",
  "aggressive_risk",
  "neutral_risk",
  "conservative_risk",
  "portfolio_manager",
];

/** Where an analyst's claims of each stance go when the next column has
 * that role: bull case to the bull researcher, bear case to the bear. */
const STANCE_TARGET: Record<Stance, string> = {
  bullish: "bull_researcher",
  bearish: "bear_researcher",
  neutral: "research_manager",
};

const STANCES: Stance[] = ["bullish", "bearish", "neutral"];
const noStances = (): Stances => ({ bullish: 0, bearish: 0, neutral: 0 });

/** The stance a rating leans to. */
export function ratingTone(rating: string): Stance {
  const r = rating.toLowerCase();
  if (r === "buy" || r === "overweight") return "bullish";
  if (r === "sell" || r === "underweight") return "bearish";
  return "neutral";
}

/** The symbols the meeting discussed, in order of first appearance. */
export function riverSymbols(events: Event[]): string[] {
  const seen: string[] = [];
  for (const e of events)
    if (e.symbol && e.type === "status" && !seen.includes(e.symbol))
      seen.push(e.symbol);
  for (const e of events)
    if (e.symbol && !seen.includes(e.symbol)) seen.push(e.symbol);
  return seen;
}

/** The symbol to open with: the one under discussion in a live meeting,
 * else the last one decided, else the last one discussed. */
export function defaultSymbol(events: Event[], live: boolean): string | null {
  let current: string | null = null;
  let decided: string | null = null;
  for (const e of events) {
    if (e.type === "status" && e.symbol) current = e.symbol;
    if (e.type === "decision") {
      const s =
        (typeof e.content.symbol === "string" && e.content.symbol) || e.symbol;
      if (s) decided = s;
    }
  }
  if (live && current) return current;
  return decided ?? current ?? riverSymbols(events).at(-1) ?? null;
}

/** The meeting's events about one symbol. */
export function symbolEvents(events: Event[], symbol: string): Event[] {
  return events.filter((e) => e.symbol === symbol);
}

function columnOf(roleId: string, stageColumn: Map<string, number>) {
  const fixed = ROLE_COLUMN[roleId];
  if (fixed !== undefined) return fixed;
  if (zoneOf(roleId) === "analysis") return 1;
  return stageColumn.get(roleId);
}

/** The opinion river for one symbol, from that symbol's events (or the
 * first part of them, mid-replay). Every band is counted from the events;
 * see `Basis` for what each kind of band counts. */
export function riverModel(events: Event[], symbol: string): RiverModel {
  const own = events.filter((e) => e.symbol === symbol);
  const stageColumn = new Map<string, number>();
  const skipped = new Set<number>();
  for (const e of own) {
    if (e.type !== "status" || typeof e.content.stage !== "string") continue;
    const col = STAGE_COLUMN[e.content.stage];
    if (col === undefined) continue;
    if (e.content.skipped === true) skipped.add(col);
    else skipped.delete(col);
    if (Array.isArray(e.content.roles))
      for (const r of e.content.roles)
        if (typeof r === "string" && !stageColumn.has(r))
          stageColumn.set(r, col);
  }

  const nodes = new Map<string, RiverNode>();
  const appeared: string[] = [];
  const blank = (
    id: string,
    kind: RiverNode["kind"],
    column: number,
  ): RiverNode => ({
    id,
    kind,
    column,
    value: 0,
    claims: noStances(),
    speeches: 0,
    calls: 0,
    decisions: 0,
  });
  const roleNode = (roleId: string): RiverNode | null => {
    const id = `role:${roleId}`;
    const have = nodes.get(id);
    if (have) return have;
    const column = columnOf(roleId, stageColumn);
    if (column === undefined) return null;
    const node = { ...blank(id, "role", column), roleId };
    nodes.set(id, node);
    appeared.push(roleId);
    return node;
  };

  const callLinks = new Map<string, Omit<RiverLink, "id">>();
  const totals = noStances();
  let decision: RiverDecision | null = null;
  let order: RiverModel["order"] = null;
  let moderatorSpeeches = 0;
  const moderatorColumns = new Set<number>();
  let segment = 0;

  for (const e of own) {
    if (e.type === "status" && typeof e.content.stage === "string")
      segment = Math.max(segment, stageSegment(e.content.stage));
    if (e.sender === "manager") {
      if (e.type === "speech") {
        moderatorSpeeches += 1;
        moderatorColumns.add(segment + 1);
      }
      continue;
    }
    if (e.type === "order_status") {
      order = {
        status: typeof e.content.status === "string" ? e.content.status : "",
        reason: typeof e.content.reason === "string" ? e.content.reason : "",
      };
      continue;
    }
    if (e.type !== "speech" && e.type !== "tool_call" && e.type !== "decision")
      continue;
    const role = roleNode(e.sender);
    if (!role) continue;
    if (e.type === "speech") {
      role.speeches += 1;
      const claims = e.content.claims;
      if (!Array.isArray(claims)) continue;
      for (const raw of claims) {
        const claim = raw as { text?: unknown; stance?: unknown };
        if (typeof claim.text !== "string") continue;
        const stance = STANCES.find((s) => s === claim.stance) ?? "neutral";
        role.claims[stance] += 1;
        totals[stance] += 1;
      }
    } else if (e.type === "tool_call") {
      const server = e.content.server;
      if (typeof server !== "string" || role.column < 1) continue;
      role.calls += 1;
      const column = role.column - 1;
      const id = `source:${server}@${column}`;
      let src = nodes.get(id);
      if (!src) {
        src = { ...blank(id, "source", column), source: server };
        nodes.set(id, src);
      }
      src.calls += 1;
      src.value += 1;
      const key = `${id}|${role.id}`;
      const link = callLinks.get(key);
      if (link) link.value += 1;
      else
        callLinks.set(key, {
          source: id,
          target: role.id,
          value: 1,
          tone: "data",
          basis: "calls",
        });
    } else {
      role.decisions += 1;
      const rating =
        typeof e.content.rating === "string" ? e.content.rating : "";
      decision = {
        rating,
        weight:
          typeof e.content.target_weight_pct === "string"
            ? e.content.target_weight_pct
            : "",
        by: e.sender,
        tone: ratingTone(rating),
      };
    }
  }

  const roleNodes = [...nodes.values()].filter((n) => n.kind === "role");
  for (const n of roleNodes) {
    const claimed = n.claims.bullish + n.claims.bearish + n.claims.neutral;
    n.value = claimed > 0 ? claimed : n.speeches + n.decisions;
  }
  if (decision) {
    const d = blank("decision", "decision", DECISION_COLUMN);
    d.value = 1;
    nodes.set(d.id, d);
  }

  const roleRank = (roleId: string) => {
    const fixed = ROLE_ORDER.indexOf(roleId);
    return fixed >= 0 ? fixed : ROLE_ORDER.length + appeared.indexOf(roleId);
  };
  // A source sits below the roles of its column, next to the first role it
  // feeds, so its bands cross as few others as can be.
  const rank = (n: RiverNode) => {
    if (n.kind === "decision") return 0;
    if (n.kind === "role") return roleRank(n.roleId ?? "");
    let best = Number.MAX_SAFE_INTEGER;
    for (const l of callLinks.values())
      if (l.source === n.id)
        best = Math.min(best, roleRank(l.target.slice("role:".length)));
    return 1000 + best;
  };
  const ordered = [...nodes.values()].sort(
    (a, b) =>
      a.column - b.column ||
      rank(a) - rank(b) ||
      (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
  );

  const receivers = (column: number) =>
    ordered.filter((n) => n.column === column && n.kind !== "source");
  const nextColumn = (column: number): RiverNode[] => {
    for (let c = column + 1; c < COLUMNS.length; c++) {
      const found = receivers(c);
      if (found.length > 0) return found;
    }
    return [];
  };

  const links: Omit<RiverLink, "id">[] = [...callLinks.values()];
  for (const n of ordered) {
    if (n.kind !== "role" || n.value === 0) continue;
    const next = nextColumn(n.column);
    if (next.length === 0) continue;
    const claimed = n.claims.bullish + n.claims.bearish + n.claims.neutral;
    if (claimed > 0) {
      for (const stance of STANCES) {
        const count = n.claims[stance];
        if (count === 0) continue;
        const exact = next.find((r) => r.roleId === STANCE_TARGET[stance]);
        const fallback = next.find((r) => r.roleId === "research_manager");
        const targets = exact ? [exact] : fallback ? [fallback] : next;
        for (const t of targets)
          links.push({
            source: n.id,
            target: t.id,
            value: count,
            tone: stance,
            basis: "stance",
          });
      }
      continue;
    }
    const tone: Tone =
      n.decisions > 0 ? lastTone(own, n.roleId ?? "") : "neutral";
    for (const t of next)
      links.push({
        source: n.id,
        target: t.id,
        value: n.value,
        tone,
        basis: n.decisions > 0 ? "decision" : "speech",
      });
  }

  return {
    symbol,
    nodes: ordered,
    links: links.map((l) => ({
      id: `${l.source}|${l.target}|${l.tone}`,
      ...l,
    })),
    decision,
    totals,
    moderator: {
      speeches: moderatorSpeeches,
      columns: [...moderatorColumns].sort((a, b) => a - b),
    },
    skipped: [...skipped].sort((a, b) => a - b),
    order,
  };
}

function lastTone(events: Event[], roleId: string): Stance {
  let tone: Stance = "neutral";
  for (const e of events)
    if (e.type === "decision" && e.sender === roleId)
      tone = ratingTone(
        typeof e.content.rating === "string" ? e.content.rating : "",
      );
  return tone;
}

/** The replay bar's six stage segments; segment s runs from column s to
 * column s + 1, so the bar lines up with the river above it. */
export const SEGMENTS = [
  "analysis",
  "research",
  "trading",
  "risk",
  "portfolio",
  "decision",
] as const;

const STAGE_SEGMENT: Record<string, number> = {
  analysts: 0,
  debate: 1,
  research_manager: 1,
  trader: 2,
  risk_debate: 3,
  portfolio_manager: 4,
  manager_report: 5,
  execution: 5,
  manager_followup: 5,
  manager_close: 5,
};

export function stageSegment(stage: string): number {
  return STAGE_SEGMENT[stage] ?? 0;
}

/** Each event's segment: that of the latest stage begun before it. */
export function eventSegments(events: Event[]): number[] {
  let segment = 0;
  return events.map((e) => {
    if (e.type === "status" && typeof e.content.stage === "string")
      segment = Math.max(segment, stageSegment(e.content.stage));
    return segment;
  });
}

/** Where on the bar the first `cursor` events reach, in segment units
 * (0 = start of the first segment, 6 = end of the last). */
export function barPosition(segments: number[], cursor: number): number {
  if (cursor <= 0 || segments.length === 0) return 0;
  const last = Math.min(cursor, segments.length) - 1;
  const seg = segments[last] ?? 0;
  let first = last;
  while (first > 0 && segments[first - 1] === seg) first -= 1;
  let end = last;
  while (end + 1 < segments.length && segments[end + 1] === seg) end += 1;
  return seg + (last - first + 1) / (end - first + 1);
}

/** The number of events shown when the bar is pressed at `position`. */
export function cursorAtPosition(segments: number[], position: number): number {
  if (position <= 0) return 0;
  const seg = Math.floor(position);
  const frac = position - seg;
  const inSeg: number[] = [];
  segments.forEach((s, i) => {
    if (s === seg) inSeg.push(i);
  });
  if (inSeg.length === 0) {
    let n = 0;
    for (const s of segments) if (s < position) n += 1;
    return n;
  }
  const first = inSeg[0] ?? 0;
  return first + Math.round(frac * inSeg.length);
}
