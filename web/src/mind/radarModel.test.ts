import { describe, expect, it } from "vitest";
import type { Event } from "../api/types.gen";
import { buildMindGraph } from "./graph";
import { radarModel, sectorOf, timelineMarks } from "./radarModel";

let seq = 0;
const ev = (
  type: Event["type"],
  sender: string,
  content: object,
  symbol: string | null = "NVDA",
): Event =>
  ({
    meeting_id: "m1",
    seq: ++seq,
    at: "2026-12-17T00:00:00Z",
    sender,
    type,
    symbol,
    decision_id: null,
    parent_seq: null,
    content,
  }) as Event;

describe("sectorOf", () => {
  it("puts support roles with management", () => {
    expect(sectorOf("technical_analyst")).toBe("analysis");
    expect(sectorOf("bull_researcher")).toBe("research");
    expect(sectorOf("trader")).toBe("trading");
    expect(sectorOf("neutral_risk")).toBe("risk");
    expect(sectorOf("manager")).toBe("management");
    expect(sectorOf("execution")).toBe("management");
  });
});

describe("radarModel", () => {
  seq = 0;
  const events = [
    ev("status", "system", { stage: "analysts" }),
    ev("tool_call", "technical_analyst", {
      call_id: "ta#1",
      server: "market-data",
      tool: "bars",
    }),
    ev("tool_call", "technical_analyst", {
      call_id: "ta#2",
      server: "market-data",
      tool: "quote",
    }),
    ev("data_status", "manager", {
      items: [{ source: "social", state: "stale", detail: "old" }],
    }),
    ev("speech", "technical_analyst", {
      claims: [
        { text: "Up", sources: ["ta#1"], stance: "bullish" },
        { text: "Down", sources: [], stance: "bearish" },
        { text: "Flat", sources: [], stance: "neutral" },
      ],
    }),
    ev("speech", "news_analyst", {
      claims: [{ text: "News", sources: ["ta#2"], stance: "bullish" }],
    }),
    ev("speech", "bull_researcher", { text: "Buy it" }),
    ev("decision", "trader", { symbol: "NVDA", rating: "buy" }),
    ev("decision", "portfolio_manager", {
      symbol: "NVDA",
      rating: "hold",
      target_weight_pct: "0.05",
    }),
  ];
  const attendees = [
    "technical_analyst",
    "news_analyst",
    "bull_researcher",
    "trader",
    "portfolio_manager",
  ];
  const model = radarModel(
    buildMindGraph(events, attendees, { results: true }),
    events,
  );
  const role = (id: string) => model.roles.find((r) => r.roleId === id);

  it("counts claims by stance, speeches and tool calls per role", () => {
    const ta = role("technical_analyst");
    expect(ta?.claims).toBe(3);
    expect(ta?.stances).toEqual({ bullish: 1, bearish: 1, neutral: 1 });
    expect(ta?.calls).toBe(2);
    expect(ta?.speeches).toBe(1);
    expect(ta?.activity).toBe(6);
    expect(role("bull_researcher")?.speeches).toBe(1);
    expect(role("bull_researcher")?.claims).toBe(0);
    expect(model.totals).toEqual({ bullish: 2, bearish: 1, neutral: 1 });
  });

  it("counts calls per source and who used it, once per use", () => {
    const md = model.sources.find((s) => s.name === "market-data");
    expect(md?.calls).toBe(2);
    // The analyst's own calls count once though a claim cites one of them;
    // the news analyst cited a call it did not make.
    expect(md?.users.get("technical_analyst")).toBe(2);
    expect(md?.users.get("news_analyst")).toBe(1);
    expect(role("technical_analyst")?.sources.get("source:market-data")).toBe(
      2,
    );
    const social = model.sources.find((s) => s.name === "social");
    expect(social?.state).toBe("stale");
    expect(social?.calls).toBe(0);
  });

  it("keeps the latest decision and one per symbol", () => {
    expect(model.latest?.rating).toBe("hold");
    expect(model.latest?.weight).toBe("0.05");
    expect(model.decisions).toHaveLength(1);
    expect(model.symbol).toBe("NVDA");
  });
});

describe("timelineMarks", () => {
  it("marks phase changes for a one-symbol meeting", () => {
    seq = 0;
    const events = [
      ev("status", "system", { stage: "manager_open" }, null),
      ev("speech", "manager", {}),
      ev("status", "system", { stage: "analysts" }),
      ev("status", "system", { stage: "debate" }),
      ev("status", "system", { stage: "research_manager" }),
      ev("status", "system", { stage: "trader" }),
      ev("status", "system", { stage: "risk_debate" }),
      ev("status", "system", { stage: "portfolio_manager" }),
      ev("status", "system", { stage: "execution" }),
    ];
    expect(timelineMarks(events).map((m) => [m.index, m.label])).toEqual([
      [0, { phase: "open" }],
      [2, { phase: "analysis" }],
      [3, { phase: "research" }],
      [5, { phase: "trading" }],
      [6, { phase: "risk" }],
      [7, { phase: "decision" }],
    ]);
  });

  it("marks where each symbol starts when there are several", () => {
    seq = 0;
    const events = [
      ev("status", "system", { stage: "manager_open" }, null),
      ev("status", "system", { stage: "analysts" }, "AAPL"),
      ev("status", "system", { stage: "trader" }, "AAPL"),
      ev("status", "system", { stage: "analysts" }, "MSFT"),
      ev("status", "system", { stage: "trader" }, "MSFT"),
      ev("status", "system", { stage: "manager_close" }, null),
    ];
    expect(timelineMarks(events).map((m) => [m.index, m.label])).toEqual([
      [0, { phase: "open" }],
      [1, { symbol: "AAPL" }],
      [3, { symbol: "MSFT" }],
    ]);
  });
});
