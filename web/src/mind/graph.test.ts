import { describe, expect, it } from "vitest";
import type { Event } from "../api/types.gen";
import { buildMindGraph } from "./graph";

let seq = 0;
const ev = (
  type: Event["type"],
  sender: string,
  content: object,
  parent: number | null = null,
  symbol: string | null = null,
): Event =>
  ({
    meeting_id: "m1",
    seq: ++seq,
    at: "2026-12-17T00:00:00Z",
    sender,
    type,
    symbol,
    decision_id: null,
    parent_seq: parent,
    content,
  }) as Event;

describe("buildMindGraph", () => {
  const call = ev("tool_call", "analyst", {
    call_id: "analyst@scan#0-1",
    server: "moomoo",
    tool: "quote",
    arguments: {},
  });
  const events = [
    call,
    ev(
      "tool_result",
      "analyst",
      { call_id: "analyst@scan#0-1", result: "ok", is_error: false },
      call.seq,
    ),
    ev("data_status", "manager", {
      items: [
        { source: "moomoo", state: "stale", detail: "old" },
        { source: "news", state: "ok", detail: "" },
      ],
    }),
    ev("speech", "analyst", {
      view: "bullish",
      claims: [
        {
          text: "Breakout",
          sources: ["[analyst@scan#0-1]"],
          stance: "bullish",
        },
        { text: "Rumour", sources: ["analyst@scan#9-9"], stance: "bearish" },
      ],
    }),
  ];
  const g = buildMindGraph(events, ["analyst", "manager"]);

  it("builds core, role, claim and source nodes", () => {
    expect(
      g.nodes.filter((n) => n.kind === "role").map((n) => n.roleId),
    ).toEqual(["analyst", "manager"]);
    expect(
      g.nodes.filter((n) => n.kind === "claim").map((n) => n.stance),
    ).toEqual(["bullish", "bearish"]);
    const sources = g.nodes.filter((n) => n.kind === "source");
    expect(sources.map((n) => [n.text, n.state])).toEqual([
      ["moomoo", "stale"],
      ["news", "ok"],
    ]);
  });
  it("links roles to core and claims to roles", () => {
    expect(g.links.filter((l) => l.kind === "feeds")).toHaveLength(2);
    expect(g.links.filter((l) => l.kind === "belongs")).toHaveLength(2);
  });
  it("cites only resolvable sources", () => {
    const cites = g.links.filter((l) => l.kind === "cites");
    expect(cites).toEqual([
      {
        source: expect.stringMatching(/^claim:/),
        target: "source:moomoo",
        kind: "cites",
      },
    ]);
  });
  it("resolves a call's server by its call_id", () => {
    const c2 = ev("tool_call", "analyst", {
      call_id: "a#1",
      server: "news",
      tool: "t",
      arguments: {},
    });
    const r2 = ev(
      "tool_result",
      "analyst",
      { result: "x", is_error: false },
      c2.seq,
    );
    const sp = ev("speech", "analyst", {
      claims: [{ text: "T", sources: ["a#1"] }],
    });
    const out = buildMindGraph([c2, r2, sp], ["analyst"]);
    expect(
      out.links.some((l) => l.kind === "cites" && l.target === "source:news"),
    ).toBe(true);
  });

  it("takes source state from the current symbol only", () => {
    const st = (symbol: string) =>
      ev("status", "manager", { stage: "scan", roles: [] }, null, symbol);
    const ds = (symbol: string | null, state: string) =>
      ev(
        "data_status",
        "manager",
        { items: [{ source: "news", state }] },
        null,
        symbol,
      );
    const out = buildMindGraph(
      [
        st("AAA"),
        ds("AAA", "missing"),
        st("BBB"),
        ds("BBB", "ok"),
        ds("AAA", "stale"),
      ],
      [],
    );
    expect(out.nodes.find((n) => n.id === "source:news")?.state).toBe("ok");
  });

  it("stamps each node with the event that brought it in", () => {
    const claim = g.nodes.find((n) => n.kind === "claim");
    expect(g.nodes.find((n) => n.id === "core")?.seq).toBe(0);
    expect(g.nodes.find((n) => n.id === "role:analyst")?.seq).toBe(0);
    expect(g.nodes.find((n) => n.id === "source:moomoo")?.seq).toBe(call.seq);
    expect(claim?.seq).toBe(events[3]?.seq);
    expect(g.nodes.find((n) => n.id === "source:moomoo")?.detail).toBe("old");
  });

  it("keeps the latest decision per symbol on the core", () => {
    const d = (sender: string, symbol: string, rating: string) =>
      ev(
        "decision",
        sender,
        {
          symbol,
          rating,
          target_weight_pct: "0.1",
          rationale: `${sender} says ${rating}`,
          confidence: "0.6",
        },
        null,
        symbol,
      );
    const out = buildMindGraph(
      [
        d("trader", "NVDA", "buy"),
        d("trader", "AAPL", "hold"),
        d("portfolio_manager", "NVDA", "overweight"),
      ],
      [],
    );
    const core = out.nodes.find((n) => n.kind === "core");
    expect(core?.decisions?.map((x) => [x.symbol, x.rating, x.by])).toEqual([
      ["NVDA", "overweight", "portfolio_manager"],
      ["AAPL", "hold", "trader"],
    ]);
    expect(buildMindGraph([], []).nodes[0]?.decisions).toBeUndefined();
  });

  describe("with tool results", () => {
    const r = buildMindGraph(events, ["analyst", "manager"], {
      results: true,
    });

    it("puts each call between the claims and its source", () => {
      const result = r.nodes.find((n) => n.kind === "result");
      expect(result).toMatchObject({
        id: `result:${call.seq}`,
        text: "moomoo.quote",
        detail: "ok",
        roleId: "analyst",
        seq: call.seq,
      });
      expect(result?.error).toBeUndefined();
      expect(r.links).toContainEqual({
        source: `result:${call.seq}`,
        target: "source:moomoo",
        kind: "from",
      });
      const cites = r.links.filter((l) => l.kind === "cites");
      expect(cites.map((l) => l.target)).toEqual([`result:${call.seq}`]);
    });

    it("flags error results and reads results by parent_seq", () => {
      const c = ev("tool_call", "analyst", {
        server: "news",
        tool: "search",
        arguments: {},
      });
      const res = ev(
        "tool_result",
        "analyst",
        { result: { message: "timeout" }, is_error: true },
        c.seq,
      );
      const out = buildMindGraph([c, res], ["analyst"], { results: true });
      const node = out.nodes.find((n) => n.kind === "result");
      expect(node?.error).toBe(true);
      expect(node?.detail).toContain("timeout");
    });

    it("leaves the hologram graph without result nodes", () => {
      expect(g.nodes.some((n) => n.kind === "result")).toBe(false);
      expect(g.links.some((l) => l.kind === "from")).toBe(false);
    });
  });

  it("orders sources by first appearance, whatever named them", () => {
    const ds = (symbol: string, source: string) =>
      ev(
        "data_status",
        "manager",
        { items: [{ source, state: "ok" }] },
        null,
        symbol,
      );
    const st = (symbol: string) =>
      ev("status", "manager", { stage: "scan", roles: [] }, null, symbol);
    const tc = ev("tool_call", "analyst", {
      call_id: "z#1",
      server: "charts",
      tool: "t",
      arguments: {},
    });
    const out = buildMindGraph(
      [st("AAA"), ds("AAA", "quotes"), tc, st("BBB"), ds("BBB", "news")],
      [],
    );
    expect(
      out.nodes.filter((n) => n.kind === "source").map((n) => n.text),
    ).toEqual(["quotes", "charts", "news"]);
    // An earlier symbol's source keeps its node, without that symbol's state.
    expect(out.nodes.find((n) => n.id === "source:quotes")?.state).toBe(
      undefined,
    );
  });
});
