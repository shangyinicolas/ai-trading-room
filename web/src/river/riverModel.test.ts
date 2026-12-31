import { describe, expect, it } from "vitest";
import type { Event, EventType } from "../api/types.gen";
import {
  barPosition,
  cursorAtPosition,
  defaultSymbol,
  eventSegments,
  riverModel,
  riverSymbols,
  symbolEvents,
} from "./riverModel";

let seq = 0;
function ev(
  type: EventType,
  sender: string,
  content: Record<string, unknown>,
  symbol: string | null = "NVDA",
): Event {
  seq += 1;
  return {
    meeting_id: "m",
    seq,
    at: new Date(Date.UTC(2026, 11, 18, 14, 0, seq)).toISOString(),
    sender,
    type,
    symbol,
    decision_id: null,
    parent_seq: null,
    content,
  };
}

const stage = (name: string, roles: string[], symbol = "NVDA", extra = {}) =>
  ev("status", "system", { stage: name, roles, ...extra }, symbol);
const call = (sender: string, server: string, symbol = "NVDA") =>
  ev("tool_call", sender, { server, tool: "t", call_id: `c${seq}` }, symbol);
const claims = (sender: string, stances: string[], symbol = "NVDA") =>
  ev(
    "speech",
    sender,
    {
      text: "x",
      claims: stances.map((stance, i) => ({
        text: `c${i}`,
        stance,
        sources: [],
      })),
    },
    symbol,
  );
const speech = (sender: string, symbol = "NVDA") =>
  ev("speech", sender, { text: "words" }, symbol);
const decision = (sender: string, rating: string, symbol = "NVDA") =>
  ev(
    "decision",
    sender,
    { symbol, rating, target_weight_pct: "0.05", rationale: "r" },
    symbol,
  );

function meeting(): Event[] {
  seq = 0;
  return [
    ev("speech", "manager", { text: "open" }, null),
    stage("analysts", ["technical_analyst", "news_analyst"]),
    call("technical_analyst", "market-data"),
    call("technical_analyst", "market-data"),
    call("news_analyst", "news"),
    claims("technical_analyst", ["bullish", "bullish", "bearish", "neutral"]),
    claims("news_analyst", ["bearish"]),
    stage("debate", ["bull_researcher", "bear_researcher"]),
    call("bull_researcher", "market-data"),
    speech("bull_researcher"),
    speech("bear_researcher"),
    speech("bull_researcher"),
    stage("research_manager", ["research_manager"]),
    speech("research_manager"),
    stage("trader", ["trader"]),
    decision("trader", "buy"),
    stage("risk_debate", [], "NVDA", { skipped: true }),
    stage("portfolio_manager", ["portfolio_manager"]),
    call("portfolio_manager", "risk-status"),
    decision("portfolio_manager", "hold"),
    stage("manager_report", ["manager"]),
    speech("manager"),
    ev("order_status", "execution", { status: "skipped", reason: "hold" }),
    stage("analysts", ["technical_analyst"], "AAPL"),
    claims("technical_analyst", ["bearish"], "AAPL"),
  ];
}

const link = (m: ReturnType<typeof riverModel>, s: string, t: string) =>
  m.links.filter((l) => l.source === s && l.target === t);

describe("riverModel", () => {
  it("draws source bands from tool calls, as tributaries where used", () => {
    const m = riverModel(meeting(), "NVDA");
    expect(link(m, "source:market-data@0", "role:technical_analyst")).toEqual([
      {
        id: "source:market-data@0|role:technical_analyst|data",
        source: "source:market-data@0",
        target: "role:technical_analyst",
        value: 2,
        tone: "data",
        basis: "calls",
      },
    ]);
    expect(
      link(m, "source:market-data@1", "role:bull_researcher")[0]?.value,
    ).toBe(1);
    expect(
      link(m, "source:risk-status@4", "role:portfolio_manager")[0]?.value,
    ).toBe(1);
    expect(m.nodes.find((n) => n.id === "source:market-data@0")?.value).toBe(2);
  });

  it("routes analyst claims by stance to the matching researcher", () => {
    const m = riverModel(meeting(), "NVDA");
    const tech = (t: string) => link(m, "role:technical_analyst", t);
    expect(tech("role:bull_researcher")).toEqual([
      expect.objectContaining({ value: 2, tone: "bullish", basis: "stance" }),
    ]);
    expect(tech("role:bear_researcher")).toEqual([
      expect.objectContaining({ value: 1, tone: "bearish" }),
    ]);
    expect(tech("role:research_manager")).toEqual([
      expect.objectContaining({ value: 1, tone: "neutral" }),
    ]);
    expect(m.nodes.find((n) => n.id === "role:technical_analyst")?.value).toBe(
      4,
    );
  });

  it("draws later stages from speeches and decisions, never invented", () => {
    const m = riverModel(meeting(), "NVDA");
    expect(link(m, "role:bull_researcher", "role:trader")).toEqual([
      expect.objectContaining({ value: 2, tone: "neutral", basis: "speech" }),
    ]);
    expect(link(m, "role:research_manager", "role:trader")[0]?.value).toBe(1);
    // Risk was skipped: the trader's proposal goes straight to the PM, in
    // the colour of its rating.
    expect(link(m, "role:trader", "role:portfolio_manager")).toEqual([
      expect.objectContaining({ value: 1, tone: "bullish", basis: "decision" }),
    ]);
    expect(link(m, "role:portfolio_manager", "decision")).toEqual([
      expect.objectContaining({ value: 1, tone: "neutral" }),
    ]);
    expect(m.skipped).toEqual([4]);
    expect(m.decision).toEqual({
      rating: "hold",
      weight: "0.05",
      by: "portfolio_manager",
      tone: "neutral",
    });
    expect(m.order).toEqual({ status: "skipped", reason: "hold" });
    expect(m.totals).toEqual({ bullish: 2, bearish: 2, neutral: 1 });
    expect(m.moderator).toEqual({ speeches: 1, columns: [6] });
  });

  it("keeps symbols apart and orders each column", () => {
    const m = riverModel(meeting(), "AAPL");
    expect(m.nodes.map((n) => n.id)).toEqual(["role:technical_analyst"]);
    expect(m.links).toEqual([]);
    const nvda = riverModel(meeting(), "NVDA");
    const column = (c: number) =>
      nvda.nodes.filter((n) => n.column === c).map((n) => n.id);
    expect(column(1)).toEqual([
      "role:technical_analyst",
      "role:news_analyst",
      "source:market-data@1",
    ]);
    expect(column(2)).toEqual([
      "role:bull_researcher",
      "role:research_manager",
      "role:bear_researcher",
    ]);
    expect(nvda.nodes.filter((n) => n.column === 0).map((n) => n.id)).toEqual([
      "source:market-data@0",
      "source:news@0",
    ]);
  });

  it("grows with the events: a band waits for its receiver", () => {
    const all = meeting();
    const early = riverModel(all.slice(0, 8), "NVDA");
    expect(early.nodes.some((n) => n.column === 2)).toBe(false);
    expect(early.links.every((l) => l.basis === "calls")).toBe(true);
    expect(early.decision).toBeNull();
  });

  it("sends claims to the research manager when the side is missing", () => {
    seq = 0;
    const m = riverModel(
      [claims("technical_analyst", ["bullish"]), speech("research_manager")],
      "NVDA",
    );
    expect(link(m, "role:technical_analyst", "role:research_manager")).toEqual([
      expect.objectContaining({ value: 1, tone: "bullish" }),
    ]);
  });
});

describe("symbols", () => {
  it("lists symbols and picks the one to open", () => {
    const all = meeting();
    expect(riverSymbols(all)).toEqual(["NVDA", "AAPL"]);
    expect(defaultSymbol(all, false)).toBe("NVDA");
    expect(defaultSymbol(all, true)).toBe("AAPL");
    expect(defaultSymbol([], false)).toBeNull();
    expect(symbolEvents(all, "AAPL")).toHaveLength(2);
  });
});

describe("replay bar", () => {
  it("places events on stage segments and back", () => {
    const own = symbolEvents(meeting(), "NVDA");
    const segs = eventSegments(own);
    expect(segs[0]).toBe(0);
    expect(segs.at(-1)).toBe(5);
    expect(barPosition(segs, 0)).toBe(0);
    expect(barPosition(segs, own.length)).toBe(6);
    // Every event in the analysts stage: the end of segment 0.
    const analysts = segs.filter((s) => s === 0).length;
    expect(barPosition(segs, analysts)).toBe(1);
    expect(cursorAtPosition(segs, 1)).toBe(analysts);
    expect(cursorAtPosition(segs, 6)).toBe(own.length);
    // The skipped risk stage has no events: pressing it shows up to there.
    expect(cursorAtPosition(segs, 3.5)).toBe(segs.filter((s) => s < 4).length);
    for (let c = 0; c <= own.length; c++)
      expect(cursorAtPosition(segs, barPosition(segs, c))).toBe(c);
  });
});
