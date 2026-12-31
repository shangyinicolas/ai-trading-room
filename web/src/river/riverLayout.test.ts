import { describe, expect, it } from "vitest";
import {
  type LayoutLinkIn,
  type LayoutNodeIn,
  labelBox,
  type PlacedNode,
  type RiverLayout,
  riverLayout,
} from "./riverLayout";

const node = (
  id: string,
  column: number,
  value: number,
  labels: string[] = [`${id} ${value}`],
  extra: Partial<LayoutNodeIn> = {},
): LayoutNodeIn => ({ id, column, value, labels, ...extra });

const NODES: LayoutNodeIn[] = [
  node("market-data", 0, 101, ["market-data 101", "market 101"], {
    mono: true,
  }),
  node("fundamentals", 0, 17, ["fundamentals 17", "fundam. 17"], {
    mono: true,
  }),
  node("news", 0, 22, undefined, { mono: true }),
  node("social", 0, 2, undefined, { mono: true }),
  node("tech", 1, 75, ["Technical Analyst 75", "Technical 75"]),
  node("fund", 1, 37, ["Fundamentals Analyst 37", "Fundam. 37"]),
  node("newsA", 1, 54, ["News Analyst 54", "News 54"]),
  node("senti", 1, 5, ["Sentiment Analyst 5", "Sentiment 5"]),
  node("bull", 2, 14, ["Bull Researcher 14", "Bull 14"]),
  node("rm", 2, 8, ["Research Manager 8", "Research 8"]),
  node("bear", 2, 12, ["Bear Researcher 12", "Bear 12"]),
  node("trader", 3, 7, ["Trader 7"]),
  node("risk-status", 3, 12, ["risk-status 12", "risk 12"], { mono: true }),
  node("agg", 4, 4, ["Aggressive Risk 4", "Aggressive 4"]),
  node("neu", 4, 3, ["Neutral Risk 3", "Neutral 3"]),
  node("con", 4, 4, ["Conservative Risk 4", "Conser. 4"]),
  node("pm", 5, 9, ["Portfolio Manager 9"]),
  node("decision", 6, 1, [], { card: true }),
];

const LINKS: LayoutLinkIn[] = [
  { id: "market-data>tech", source: "market-data", target: "tech", value: 70 },
  { id: "market-data>fund", source: "market-data", target: "fund", value: 25 },
  {
    id: "fundamentals>fund",
    source: "fundamentals",
    target: "fund",
    value: 13,
  },
  { id: "news>newsA", source: "news", target: "newsA", value: 26 },
  { id: "social>senti", source: "social", target: "senti", value: 2 },
  { id: "tech>bull", source: "tech", target: "bull", value: 38 },
  { id: "tech>rm", source: "tech", target: "rm", value: 15 },
  { id: "tech>bear", source: "tech", target: "bear", value: 22 },
  { id: "newsA>bear", source: "newsA", target: "bear", value: 18 },
  { id: "bull>trader", source: "bull", target: "trader", value: 14 },
  { id: "rm>trader", source: "rm", target: "trader", value: 8 },
  { id: "bear>trader", source: "bear", target: "trader", value: 12 },
  { id: "trader>agg", source: "trader", target: "agg", value: 3 },
  { id: "risk-status>con", source: "risk-status", target: "con", value: 4 },
  { id: "agg>pm", source: "agg", target: "pm", value: 4 },
  { id: "con>pm", source: "con", target: "pm", value: 4 },
  { id: "pm>decision", source: "pm", target: "decision", value: 1 },
  { id: "ghost>pm", source: "ghost", target: "pm", value: 3 },
];

function at(layout: RiverLayout, id: string): PlacedNode {
  const n = layout.nodes.get(id);
  if (!n) throw new Error(`no node ${id}`);
  return n;
}

function col(layout: RiverLayout, i: number): number {
  return layout.columns[i] ?? Number.NaN;
}

function overlaps(layout: RiverLayout): string[] {
  const boxes = [...layout.nodes.values()]
    .filter((n) => n.label)
    .map((n) => ({ id: n.id, b: labelBox(n) }));
  const bars = [...layout.nodes.values()];
  const bad: string[] = [];
  for (let i = 0; i < boxes.length; i++) {
    const a = boxes[i];
    if (!a) continue;
    for (let j = i + 1; j < boxes.length; j++) {
      const b = boxes[j];
      if (!b) continue;
      if (
        a.b.x0 < b.b.x1 &&
        b.b.x0 < a.b.x1 &&
        a.b.y0 < b.b.y1 &&
        b.b.y0 < a.b.y1
      )
        bad.push(`${a.id}/${b.id}`);
    }
    for (const bar of bars)
      if (
        a.b.x0 < bar.x + bar.w &&
        bar.x < a.b.x1 &&
        a.b.y0 < bar.y + bar.h &&
        bar.y < a.b.y1
      )
        bad.push(`${a.id} on bar ${bar.id}`);
  }
  return bad;
}

describe("riverLayout across", () => {
  const layout = riverLayout(NODES, LINKS, {
    width: 1440,
    height: 690,
    vertical: false,
  });

  it("puts columns left to right and the card last", () => {
    for (let i = 1; i < layout.columns.length; i++)
      expect(col(layout, i)).toBeGreaterThan(col(layout, i - 1));
    const card = at(layout, "decision");
    expect(card.x + card.w).toBeLessThanOrEqual(1440);
    expect(layout.width).toBe(1440);
  });

  it("sizes bars by value and keeps them inside the stage", () => {
    const tech = at(layout, "tech");
    const senti = at(layout, "senti");
    expect(tech.h).toBeGreaterThan(senti.h * 5);
    for (const n of layout.nodes.values()) {
      expect(n.y).toBeGreaterThanOrEqual(0);
      expect(n.y + n.h).toBeLessThanOrEqual(layout.height);
    }
    expect(layout.height).toBe(690);
  });

  it("never overlaps labels with each other or with bars", () => {
    expect(overlaps(layout)).toEqual([]);
    const narrow = riverLayout(NODES, LINKS, {
      width: 980,
      height: 690,
      vertical: false,
    });
    expect(overlaps(narrow)).toEqual([]);
    expect(at(narrow, "fund").label).toBe("Fundam. 37");
  });

  it("draws a band per known link, deterministically", () => {
    expect(layout.links).toHaveLength(LINKS.length - 1);
    expect(layout.links.every((l) => l.d.startsWith("M"))).toBe(true);
    const again = riverLayout(NODES, LINKS, {
      width: 1440,
      height: 690,
      vertical: false,
    });
    expect(again.links).toEqual(layout.links);
  });

  it("draws a small river thin", () => {
    const small = riverLayout(
      [node("a", 0, 1), node("b", 1, 1)],
      [{ id: "a>b", source: "a", target: "b", value: 1 }],
      { width: 1440, height: 690, vertical: false },
    );
    expect(at(small, "a").h).toBeLessThan(100);
  });

  it("grows past the stage instead of overlapping when crowded", () => {
    const many = Array.from({ length: 30 }, (_, i) => node(`n${i}`, 1, 1));
    const crowded = riverLayout(many, [], {
      width: 1440,
      height: 400,
      vertical: false,
    });
    expect(crowded.height).toBeGreaterThan(400);
    expect(overlaps(crowded)).toEqual([]);
  });
});

describe("riverLayout down", () => {
  const layout = riverLayout(NODES, LINKS, {
    width: 390,
    height: 700,
    vertical: true,
  });

  it("flows top to bottom with short labels", () => {
    for (let i = 1; i < layout.columns.length; i++)
      expect(col(layout, i)).toBeGreaterThan(col(layout, i - 1));
    expect(at(layout, "tech").label).toBe("Technical 75");
    expect(at(layout, "tech").y).toBeGreaterThan(at(layout, "market-data").y);
  });

  it("fits the phone width without overlaps", () => {
    expect(layout.width).toBe(390);
    for (const n of layout.nodes.values()) {
      expect(n.x).toBeGreaterThanOrEqual(0);
      expect(n.x + Math.max(n.w, n.labelWidth)).toBeLessThanOrEqual(390);
    }
    expect(overlaps(layout)).toEqual([]);
  });
});

describe("bands passing over a column", () => {
  it("keeps that column's bars clear of them", () => {
    const nodes = [
      node("trader", 3, 1),
      node("md", 4, 6, ["market-data 6"], { mono: true }),
      node("pm", 5, 1),
    ];
    const links = [
      { id: "t", source: "trader", target: "pm", value: 1 },
      { id: "m", source: "md", target: "pm", value: 6 },
    ];
    for (const vertical of [false, true]) {
      const layout = riverLayout(nodes, links, {
        width: vertical ? 390 : 1440,
        height: 690,
        vertical,
      });
      const t = at(layout, "trader");
      const m = at(layout, "md");
      if (vertical)
        expect(m.x > t.x + t.w || m.x + Math.max(m.w, m.labelWidth) < t.x).toBe(
          true,
        );
      else expect(labelBox(m).y0).toBeGreaterThan(t.y + t.h);
    }
  });
});
