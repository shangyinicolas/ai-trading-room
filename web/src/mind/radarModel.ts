import type { Event } from "../api/types.gen";
import { zoneOf } from "../people/look";
import type { MindDecision, MindLink, MindNode } from "./graph";

/** The five sectors of the radar disc, in clockwise order. Support roles
 * (execution and the like) sit with management. */
export const SECTORS = [
  "management",
  "risk",
  "trading",
  "research",
  "analysis",
] as const;
export type Sector = (typeof SECTORS)[number];

export function sectorOf(roleId: string): Sector {
  const zone = zoneOf(roleId);
  return zone === "support" ? "management" : zone;
}

export interface Stances {
  bullish: number;
  bearish: number;
  neutral: number;
}

export interface RadarRole {
  /** The graph node id, `role:<roleId>`. */
  id: string;
  roleId: string;
  sector: Sector;
  claims: number;
  stances: Stances;
  speeches: number;
  calls: number;
  /** Claims, tool calls and speeches: what puts a role near the centre. */
  activity: number;
  /** Source node id -> tool calls to it and citations of it by this role. */
  sources: Map<string, number>;
}

export interface RadarSource {
  /** The graph node id, `source:<name>`. */
  id: string;
  name: string;
  calls: number;
  state?: "ok" | "stale" | "missing";
  /** Role id -> tool calls and citations by that role. */
  users: Map<string, number>;
}

export interface RadarModel {
  roles: RadarRole[];
  sources: RadarSource[];
  totals: Stances;
  /** The latest decision made, if any. */
  latest: MindDecision | null;
  /** Every symbol's latest decision, in order of first decision. */
  decisions: MindDecision[];
  /** The symbol under discussion at the shown moment. */
  symbol: string | null;
}

const noStances = (): Stances => ({ bullish: 0, bearish: 0, neutral: 0 });

/** What the radar shows, counted from the graph (built with results) and the
 * shown events: per role its claims by stance, speeches and tool calls, per
 * source its calls and users, and the decisions. */
export function radarModel(
  graph: { nodes: MindNode[]; links: MindLink[] },
  events: Event[],
): RadarModel {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const roles = new Map<string, RadarRole>();
  for (const n of graph.nodes) {
    if (n.kind !== "role" || !n.roleId) continue;
    roles.set(n.roleId, {
      id: n.id,
      roleId: n.roleId,
      sector: sectorOf(n.roleId),
      claims: 0,
      stances: noStances(),
      speeches: 0,
      calls: 0,
      activity: 0,
      sources: new Map(),
    });
  }
  const sources = new Map<string, RadarSource>();
  for (const n of graph.nodes) {
    if (n.kind !== "source") continue;
    sources.set(n.id, {
      id: n.id,
      name: n.text ?? n.id,
      calls: 0,
      ...(n.state ? { state: n.state } : {}),
      users: new Map(),
    });
  }
  const use = (roleId: string | undefined, sourceId: string | undefined) => {
    const role = roleId ? roles.get(roleId) : undefined;
    const source = sourceId ? sources.get(sourceId) : undefined;
    if (!role || !source) return;
    role.sources.set(source.id, (role.sources.get(source.id) ?? 0) + 1);
    source.users.set(role.roleId, (source.users.get(role.roleId) ?? 0) + 1);
  };

  const sourceOf = new Map<string, string>();
  for (const l of graph.links)
    if (l.kind === "from") sourceOf.set(l.source, l.target);

  const totals = noStances();
  for (const n of graph.nodes) {
    if (n.kind === "claim") {
      const role = roles.get(n.roleId ?? "");
      if (!role) continue;
      const stance = n.stance ?? "neutral";
      role.claims += 1;
      role.stances[stance] += 1;
      totals[stance] += 1;
    } else if (n.kind === "result") {
      const source = sources.get(sourceOf.get(n.id) ?? "");
      if (source) source.calls += 1;
      const role = roles.get(n.roleId ?? "");
      if (role) role.calls += 1;
      use(n.roleId, sourceOf.get(n.id));
    }
  }
  for (const l of graph.links) {
    if (l.kind !== "cites") continue;
    const claim = byId.get(l.source);
    const target = byId.get(l.target);
    const sourceId =
      target?.kind === "result" ? sourceOf.get(target.id) : target?.id;
    if (target?.kind === "result" && target.roleId === claim?.roleId) continue;
    use(claim?.roleId, sourceId);
  }

  let symbol: string | null = null;
  let latest: MindDecision | null = null;
  const decisions = new Map<string, MindDecision>();
  for (const e of events) {
    if (e.type === "speech") {
      const role = roles.get(e.sender);
      if (role) role.speeches += 1;
    } else if (e.type === "status" && typeof e.content.stage === "string") {
      symbol = e.symbol ?? symbol;
    } else if (e.type === "decision") {
      const s =
        (typeof e.content.symbol === "string" && e.content.symbol) ||
        e.symbol ||
        "";
      if (!s) continue;
      latest = {
        symbol: s,
        rating: typeof e.content.rating === "string" ? e.content.rating : "",
        weight:
          typeof e.content.target_weight_pct === "string"
            ? e.content.target_weight_pct
            : "",
        rationale:
          typeof e.content.rationale === "string" ? e.content.rationale : "",
        by: e.sender,
      };
      decisions.set(s, latest);
    }
  }
  for (const role of roles.values())
    role.activity = role.claims + role.calls + role.speeches;

  return {
    roles: [...roles.values()],
    sources: [...sources.values()],
    totals,
    latest,
    decisions: [...decisions.values()],
    symbol,
  };
}

/** Phases of a meeting as the timeline names them. */
export const PHASES = [
  "open",
  "analysis",
  "research",
  "trading",
  "risk",
  "decision",
] as const;
export type Phase = (typeof PHASES)[number];

const STAGE_PHASE: Record<string, Phase> = {
  manager_open: "open",
  core_etf: "open",
  list_review: "open",
  countdown: "open",
  analysts: "analysis",
  debate: "research",
  research_manager: "research",
  trader: "trading",
  risk_debate: "risk",
  portfolio_manager: "decision",
  manager_report: "decision",
  execution: "decision",
  manager_followup: "decision",
  manager_close: "decision",
};

export interface TimelineMark {
  /** Index of the event where the mark starts. */
  index: number;
  /** A phase, or with several symbols the symbol that starts there. */
  label: { phase: Phase } | { symbol: string };
}

/** Where the timeline is marked: at each change of phase for a meeting about
 * one symbol, else where each symbol's discussion starts (one meeting can
 * walk through a dozen symbols, and a dozen rounds of phases would be
 * unreadable). The opening is marked either way. */
export function timelineMarks(events: Event[]): TimelineMark[] {
  const stages: { index: number; phase: Phase; symbol: string | null }[] = [];
  events.forEach((e, index) => {
    if (e.type !== "status" || typeof e.content.stage !== "string") return;
    const phase = STAGE_PHASE[e.content.stage];
    if (phase) stages.push({ index, phase, symbol: e.symbol ?? null });
  });
  const symbols = new Set(stages.flatMap((s) => (s.symbol ? [s.symbol] : [])));
  const marks: TimelineMark[] = [];
  if (symbols.size <= 1) {
    for (const s of stages) {
      const last = marks.at(-1);
      if (last && "phase" in last.label && last.label.phase === s.phase)
        continue;
      marks.push({ index: s.index, label: { phase: s.phase } });
    }
    return marks;
  }
  let current: string | null = null;
  for (const s of stages) {
    if (s.symbol === null) {
      if (marks.length === 0)
        marks.push({ index: s.index, label: { phase: s.phase } });
      continue;
    }
    if (s.symbol === current) continue;
    current = s.symbol;
    marks.push({ index: s.index, label: { symbol: s.symbol } });
  }
  return marks;
}
