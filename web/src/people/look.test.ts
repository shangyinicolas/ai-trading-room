import { describe, expect, it } from "vitest";
import { lookOf, zoneOf } from "./look";

const IDS = [
  "technical_analyst",
  "fundamentals_analyst",
  "news_analyst",
  "sentiment_analyst",
  "bull_researcher",
  "bear_researcher",
  "research_manager",
  "trader",
  "aggressive_risk",
  "conservative_risk",
  "neutral_risk",
  "portfolio_manager",
  "manager",
  "execution",
  "coach",
];

describe("zoneOf", () => {
  it("maps the example roles", () => {
    const want = [
      "analysis",
      "analysis",
      "analysis",
      "analysis",
      "research",
      "research",
      "research",
      "trading",
      "risk",
      "risk",
      "risk",
      "management",
      "management",
      "support",
      "support",
    ];
    expect(IDS.map(zoneOf)).toEqual(want);
  });

  it("handles unseen ids", () => {
    expect(zoneOf("macro_analyst")).toBe("analysis");
    expect(zoneOf("foo")).toBe("support");
  });
});

describe("lookOf", () => {
  it("is deterministic", () => {
    for (const id of IDS) expect(lookOf(id)).toEqual(lookOf(id));
  });

  it("differs across example ids", () => {
    const keys = new Set(IDS.map((id) => JSON.stringify(lookOf(id))));
    expect(keys.size).toBeGreaterThanOrEqual(10);
  });

  it("gives ties to management, research manager and trader", () => {
    expect(lookOf("manager").tie).toBe(true);
    expect(lookOf("research_manager").tie).toBe(true);
    expect(lookOf("trader").tie).toBe(true);
    expect(lookOf("news_analyst").tie).toBe(false);
  });
});
