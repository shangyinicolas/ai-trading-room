import { describe, expect, it } from "vitest";
import {
  type Box,
  type LayoutRoleIn,
  type LayoutSourceIn,
  radarLayout,
  sourceSpan,
  textWidth,
} from "./radarLayout";
import { type Sector, sectorOf } from "./radarModel";
import { shortName } from "./SpherePage";

// A full premarket meeting: role id, claims, tool calls plus speeches.
const MEETING: [string, number, number][] = [
  ["manager", 0, 30],
  ["portfolio_manager", 0, 12],
  ["execution", 0, 12],
  ["conservative_risk", 0, 3],
  ["neutral_risk", 0, 3],
  ["aggressive_risk", 0, 3],
  ["trader", 0, 12],
  ["research_manager", 0, 14],
  ["bull_researcher", 0, 24],
  ["bear_researcher", 0, 24],
  ["news_analyst", 54, 34],
  ["technical_analyst", 75, 80],
  ["fundamentals_analyst", 37, 25],
  ["sentiment_analyst", 5, 4],
];

const NAMES: Record<string, string> = {
  manager: "Manager",
  portfolio_manager: "Portfolio Manager",
  execution: "Execution",
  conservative_risk: "Conservative Risk",
  neutral_risk: "Neutral Risk",
  aggressive_risk: "Aggressive Risk",
  trader: "Trader",
  research_manager: "Research Manager",
  bull_researcher: "Bull Researcher",
  bear_researcher: "Bear Researcher",
  news_analyst: "News Analyst",
  technical_analyst: "Technical Analyst",
  fundamentals_analyst: "Fundamentals Analyst",
  sentiment_analyst: "Sentiment Analyst",
};

function roles(size: number, withCount: boolean): LayoutRoleIn[] {
  return MEETING.map(([id, claims, other]) => {
    const full = NAMES[id] ?? id;
    // As the page does: full names only on a wide radar, and only short ones.
    const name = withCount && full.length <= 14 ? full : shortName(full);
    const text = `${name}${withCount ? ` ${claims}` : ""}`;
    return {
      id: `role:${id}`,
      sector: sectorOf(id),
      activity: claims + other,
      claims,
      label: { w: textWidth(text, size), h: size * 1.3 },
    };
  });
}

const SOURCES: [string, number, string[]][] = [
  ["market-data", 101, ["technical_analyst", "fundamentals_analyst"]],
  ["news", 22, ["news_analyst", "sentiment_analyst"]],
  ["fundamentals", 17, ["fundamentals_analyst", "technical_analyst"]],
  [
    "risk-status",
    12,
    ["conservative_risk", "neutral_risk", "portfolio_manager"],
  ],
  ["account", 6, ["portfolio_manager", "execution"]],
  ["social", 2, ["sentiment_analyst"]],
  ["unused-feed", 0, []],
];

function sources(fontSize: number): LayoutSourceIn[] {
  return SOURCES.map(([name, calls, users]) => ({
    id: `source:${name}`,
    calls,
    users: users.map((u) => [`role:${u}`, 1] as [string, number]),
    labelW: textWidth(`${name}  ${calls}`, fontSize, { mono: true }),
  }));
}

const overlap = (a: Box, b: Box) =>
  a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

const SIZES = [
  { name: "desktop", R: 250, font: 12.5, dial: 11.5, count: true },
  { name: "phone", R: 140, font: 10.5, dial: 9, count: false },
];

describe("radarLayout", () => {
  for (const size of SIZES) {
    const layout = () =>
      radarLayout(roles(size.font, size.count), sources(size.dial), {
        R: size.R,
        sectorLabelW: (s: Sector) => textWidth(s.slice(0, 3), 10),
      });

    it(`is the same for the same input (${size.name})`, () => {
      const a = layout();
      const b = layout();
      expect([...a.roles]).toEqual([...b.roles]);
      expect([...a.sources]).toEqual([...b.sources]);
    });

    it(`keeps blips and their claim dots apart (${size.name})`, () => {
      const placed = [...layout().roles.values()];
      for (let i = 0; i < placed.length; i++)
        for (let j = i + 1; j < placed.length; j++) {
          const a = placed[i];
          const b = placed[j];
          if (!a || !b) continue;
          const d = Math.hypot(a.x - b.x, a.y - b.y);
          expect(d).toBeGreaterThan(a.size + b.size);
          expect(d).toBeGreaterThan(
            Math.max(a.size, a.spread) + Math.max(b.size, b.spread),
          );
        }
    });

    it(`never lets name tags overlap or cover a blip (${size.name})`, () => {
      const l = layout();
      const placed = [...l.roles.entries()];
      for (const [id, p] of placed) {
        const b = p.label;
        expect(b.w).toBeGreaterThan(0);
        for (const [x, y] of [
          [b.x, b.y],
          [b.x + b.w, b.y + b.h],
          [b.x, b.y + b.h],
          [b.x + b.w, b.y],
        ] as const)
          expect(Math.hypot(x, y)).toBeLessThanOrEqual(l.R);
        for (const [other, q] of placed) {
          if (other === id) continue;
          expect(overlap(b, q.label)).toBe(false);
          const diamond = {
            x: q.x - q.size,
            y: q.y - q.size,
            w: 2 * q.size,
            h: 2 * q.size,
          };
          expect(overlap(b, diamond)).toBe(false);
        }
        for (const s of l.sectorLabels.values())
          expect(overlap(b, s.box)).toBe(false);
      }
    });

    it(`puts the busiest roles nearest the centre (${size.name})`, () => {
      const l = layout();
      const r = (id: string) => l.roles.get(`role:${id}`)?.r ?? 0;
      expect(r("technical_analyst")).toBeLessThan(r("sentiment_analyst"));
      expect(r("technical_analyst")).toBeLessThan(r("neutral_risk"));
      expect(r("manager")).toBeLessThan(r("execution"));
    });

    it(`gives every source its own stretch of dial (${size.name})`, () => {
      const l = layout();
      const ins = sources(size.dial);
      const stretch = ins.map((s) => {
        const at = l.sources.get(s.id);
        const half =
          Math.max(
            sourceSpan(s.calls),
            (s.labelW / l.dialText) * (180 / Math.PI),
          ) / 2;
        return { from: (at?.angle ?? 0) - half, to: (at?.angle ?? 0) + half };
      });
      for (let i = 0; i < stretch.length; i++)
        for (let j = i + 1; j < stretch.length; j++) {
          const a = stretch[i];
          const b = stretch[j];
          if (!a || !b) continue;
          const mid = (x: { from: number; to: number }) => (x.from + x.to) / 2;
          const gap = Math.abs(((mid(b) - mid(a) + 540) % 360) - 180);
          expect(gap).toBeGreaterThanOrEqual(
            (a.to - a.from) / 2 + (b.to - b.from) / 2,
          );
        }
    });
  }

  it("turns a source towards the roles that use it", () => {
    const l = radarLayout(roles(12.5, true), sources(11.5), { R: 250 });
    const analysis = l.sectors.find((s) => s.sector === "analysis");
    const angle = l.sources.get("source:market-data")?.angle ?? 0;
    const inside = (a: number) =>
      analysis !== undefined &&
      [a, a + 360, a - 360].some(
        (x) => x >= analysis.start - 10 && x <= analysis.end + 10,
      );
    expect(inside(angle)).toBe(true);
  });

  it("spreads sectors by their number of roles, analysts facing left", () => {
    const l = radarLayout(roles(12.5, true), [], { R: 250 });
    const span = (s: Sector) => {
      const x = l.sectors.find((p) => p.sector === s);
      return x ? x.end - x.start : 0;
    };
    expect(span("analysis")).toBeGreaterThan(span("trading"));
    const analysis = l.sectors.find((s) => s.sector === "analysis");
    expect(((analysis?.start ?? 0) + (analysis?.end ?? 0)) / 2).toBeCloseTo(
      180,
    );
    const total = l.sectors.reduce((sum, s) => sum + s.end - s.start, 0);
    expect(total).toBeCloseTo(360);
  });

  it("copes with an empty meeting", () => {
    const l = radarLayout([], [], { R: 200 });
    expect(l.roles.size).toBe(0);
    expect(l.sectors).toHaveLength(5);
  });
});
