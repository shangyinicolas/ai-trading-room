import type { Event } from "../api/types.gen";

/** The latest decision for one symbol, as the decision event carried it. */
export interface MindDecision {
  symbol: string;
  rating: string;
  /** Fraction of equity as a decimal string, e.g. "0.12". */
  weight: string;
  rationale: string;
  by: string;
}

export interface MindNode {
  id: string;
  kind: "core" | "role" | "claim" | "source" | "result";
  roleId?: string;
  stance?: "bullish" | "bearish" | "neutral";
  text?: string;
  /** More to read on click: a source's status detail, a tool's output. */
  detail?: string;
  state?: "ok" | "stale" | "missing";
  /** On a claim or a tool result: the symbol under discussion then. */
  symbol?: string;
  /** A tool result that came back as an error. */
  error?: boolean;
  /** Sequence number of the event that brought the node in; 0 = from the
   * start (the core and the attending roles). */
  seq?: number;
  /** On the core: the latest decision per symbol, in order of first decision. */
  decisions?: MindDecision[];
}

export interface MindLink {
  source: string;
  target: string;
  kind: "belongs" | "cites" | "feeds" | "from";
}

const STANCES = ["bullish", "bearish", "neutral"] as const;
const STATES = ["ok", "stale", "missing"] as const;
const DETAIL_MAX = 1200;

/** A citation as the claim wrote it; models sometimes keep the brackets. */
function bare(id: string): string {
  return id.trim().replace(/^\[/, "").replace(/\]$/, "").trim();
}

function clip(text: string): string {
  const chars = Array.from(text);
  return chars.length > DETAIL_MAX
    ? `${chars.slice(0, DETAIL_MAX - 1).join("")}…`
    : text;
}

function readable(value: unknown): string {
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 1) ?? "";
  } catch {
    return String(value);
  }
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** The meeting as a graph of minds: the core, the attending roles around it,
 * their claims, and the data sources the claims cite. `roles` must be the
 * attendees (including called-in bench roles): claims by others are dropped.
 * With `results`, every tool call is a node of its own between the claims
 * that cite it and the source it came from (the full-page sphere); without,
 * claims cite the source directly (the small hologram). */
export function buildMindGraph(
  events: Event[],
  roles: string[],
  opts: { results?: boolean } = {},
): { nodes: MindNode[]; links: MindLink[] } {
  const withResults = opts.results ?? false;
  const core: MindNode = { id: "core", kind: "core", seq: 0 };
  const nodes: MindNode[] = [core];
  const links: MindLink[] = [];
  const byId = new Map<string, MindNode>();
  const add = (node: MindNode): MindNode => {
    const have = byId.get(node.id);
    if (have) return have;
    byId.set(node.id, node);
    nodes.push(node);
    return node;
  };
  byId.set("core", core);
  const linked = new Set<string>();
  const link = (source: string, target: string, kind: MindLink["kind"]) => {
    const key = `${kind}|${source}|${target}`;
    if (linked.has(key)) return;
    linked.add(key);
    links.push({ source, target, kind });
  };

  for (const id of roles) {
    add({ id: `role:${id}`, kind: "role", roleId: id, seq: 0 });
    link(`role:${id}`, "core", "feeds");
  }

  // Every source, in order of first appearance, whichever event named it:
  // the sphere gives each a fixed slot on its ring in that order.
  for (const e of events) {
    if (e.type === "tool_call" && typeof e.content.server === "string") {
      const server = e.content.server;
      add({ id: `source:${server}`, kind: "source", text: server, seq: e.seq });
    } else if (e.type === "data_status" && Array.isArray(e.content.items)) {
      for (const item of e.content.items as Record<string, unknown>[]) {
        if (typeof item.source !== "string") continue;
        add({
          id: `source:${item.source}`,
          kind: "source",
          text: item.source,
          seq: e.seq,
        });
      }
    }
  }

  // call_id -> the node a citation of it points at (the source, or with
  // `results` the result node); tool_call seq -> its result node.
  const citeTarget = new Map<string, string>();
  const callSeq = new Map<string, number>();
  const resultOfCall = new Map<number, MindNode>();
  for (const e of events) {
    if (e.type !== "tool_call") continue;
    const server = e.content.server;
    if (typeof server !== "string") continue;
    const sourceId = `source:${server}`;
    let target = sourceId;
    if (withResults) {
      const tool = str(e.content.tool);
      const result = add({
        id: `result:${e.seq}`,
        kind: "result",
        roleId: e.sender,
        text: tool ? `${server}.${tool}` : server,
        seq: e.seq,
        ...(e.symbol ? { symbol: e.symbol } : {}),
      });
      resultOfCall.set(e.seq, result);
      link(result.id, sourceId, "from");
      target = result.id;
    }
    if (typeof e.content.call_id === "string") {
      citeTarget.set(bare(e.content.call_id), target);
      callSeq.set(bare(e.content.call_id), e.seq);
    }
  }
  if (withResults) {
    for (const e of events) {
      if (e.type !== "tool_result") continue;
      const bySeq =
        typeof e.content.call_id === "string"
          ? callSeq.get(bare(e.content.call_id))
          : undefined;
      const node = resultOfCall.get(bySeq ?? e.parent_seq ?? -1);
      if (!node) continue;
      node.detail = clip(readable(e.content.result));
      if (e.content.is_error === true) node.error = true;
    }
  }

  let symbol: string | null = null;
  for (const e of events) {
    if (e.type === "status" && typeof e.content.stage === "string")
      symbol = e.symbol ?? null;
  }
  // Source health for the current symbol (or the whole meeting).
  for (const e of events) {
    if (e.type !== "data_status" || !Array.isArray(e.content.items)) continue;
    if (e.symbol !== null && e.symbol !== symbol) continue;
    for (const item of e.content.items as Record<string, unknown>[]) {
      if (typeof item.source !== "string") continue;
      const node = byId.get(`source:${item.source}`);
      if (!node) continue;
      const state = STATES.find((s) => s === item.state);
      if (state) node.state = state;
      if (typeof item.detail === "string" && item.detail)
        node.detail = item.detail;
    }
  }

  for (const e of events) {
    if (e.type !== "speech" || !roles.includes(e.sender)) continue;
    const claims = e.content.claims;
    if (!Array.isArray(claims)) continue;
    claims.forEach((raw, i) => {
      const claim = raw as {
        text?: unknown;
        sources?: unknown;
        stance?: unknown;
      };
      if (typeof claim.text !== "string") return;
      const id = `claim:${e.seq}-${i}`;
      add({
        id,
        kind: "claim",
        roleId: e.sender,
        text: claim.text,
        stance: STANCES.find((s) => s === claim.stance) ?? "neutral",
        seq: e.seq,
        ...(e.symbol ? { symbol: e.symbol } : {}),
      });
      link(id, `role:${e.sender}`, "belongs");
      if (!Array.isArray(claim.sources)) return;
      for (const src of claim.sources) {
        const target = citeTarget.get(bare(String(src)));
        if (target) link(id, target, "cites");
      }
    });
  }

  const decisions = new Map<string, MindDecision>();
  for (const e of events) {
    if (e.type !== "decision") continue;
    const symbolOf = str(e.content.symbol) || e.symbol || "";
    if (!symbolOf) continue;
    // A later decision for the symbol (the portfolio manager after the
    // trader) replaces the earlier one but keeps its place.
    decisions.set(symbolOf, {
      symbol: symbolOf,
      rating: str(e.content.rating),
      weight: str(e.content.target_weight_pct),
      rationale: str(e.content.rationale),
      by: e.sender,
    });
  }
  if (decisions.size > 0) core.decisions = [...decisions.values()];
  return { nodes, links };
}
