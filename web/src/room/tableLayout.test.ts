import { describe, expect, it } from "vitest";
import { i18n } from "../i18n";
import { shortName } from "../mind/SpherePage";
import {
  DESKTOP,
  desktopTable,
  labelFor,
  overlaps,
  PHONE_TABLE,
  pickDensity,
  point,
  type TableGeometry,
  type TablePlan,
  tablePlan,
} from "./tableLayout";

const name = (id: string) => i18n.word(id);
const short = (id: string) => shortName(i18n.word(id));
const LINES = { sub: "Waiting to sit", speaking: "● Speaking" };

const FOURTEEN = [
  "manager",
  "portfolio_manager",
  "execution",
  "aggressive_risk",
  "neutral_risk",
  "conservative_risk",
  "trader",
  "research_manager",
  "bull_researcher",
  "bear_researcher",
  "sentiment_analyst",
  "news_analyst",
  "fundamentals_analyst",
  "technical_analyst",
];
const EIGHT = [
  "manager",
  "portfolio_manager",
  "trader",
  "research_manager",
  "bull_researcher",
  "bear_researcher",
  "technical_analyst",
  "news_analyst",
];
const TWENTY = [
  ...FOURTEEN,
  "macro_analyst",
  "options_analyst",
  "flow_analyst",
  "tail_risk",
  "credit_risk",
  "librarian",
];

function noOverlap(
  g: TableGeometry,
  plan: TablePlan,
  density: ReturnType<typeof pickDensity>,
  nameOf = name,
) {
  for (const who of [null, ...plan.seats.map((s) => s.id)]) {
    const labels = plan.seats.map((s) =>
      labelFor(g, s, density, s.id === who, nameOf, short, LINES),
    );
    labels.forEach((a, i) => {
      expect(a.box.l, `${plan.seats[i]?.id} left`).toBeGreaterThanOrEqual(0);
      expect(a.box.r, `${plan.seats[i]?.id} right`).toBeLessThanOrEqual(g.w);
      expect(a.box.t).toBeGreaterThanOrEqual(0);
      expect(a.box.b).toBeLessThanOrEqual(g.h);
      labels.forEach((b, j) => {
        if (j > i)
          expect(
            overlaps(a.box, b.box),
            `${plan.seats[i]?.id} / ${plan.seats[j]?.id} (speaker ${who})`,
          ).toBe(false);
      });
    });
  }
}

describe("tablePlan", () => {
  it.each([
    [8, EIGHT],
    [14, FOURTEEN],
    [20, TWENTY],
  ])("puts %i roles evenly on one circle", (n, roster) => {
    const plan = tablePlan(roster);
    expect(plan.seats).toHaveLength(n);
    expect(plan.step).toBeCloseTo(360 / n);
    const angles = plan.seats.map((s) => s.angle).sort((a, b) => a - b);
    angles.forEach((a, i) => {
      const next = angles[(i + 1) % n] as number;
      expect((next - a + 360) % 360).toBeCloseTo(360 / n);
    });
    for (const s of plan.seats) {
      const [x, y] = point(DESKTOP, s.angle, DESKTOP.rS);
      expect(Math.hypot(x - DESKTOP.cx, y - DESKTOP.cy)).toBeCloseTo(
        DESKTOP.rS,
      );
    }
  });

  it("shares the circle by role count and keeps zones together", () => {
    const plan = tablePlan(FOURTEEN);
    const sum = plan.zones.reduce((s, z) => s + (z.to - z.from), 0);
    expect(sum).toBeCloseTo(360);
    for (const z of plan.zones)
      expect(z.to - z.from).toBeCloseTo(z.count * plan.step);
    expect(plan.zones.map((z) => z.zone)).toEqual([
      "management",
      "risk",
      "trading",
      "research",
      "analysis",
    ]);
    // management centred at the top, the manager in the middle
    const mgmt = plan.zones[0];
    expect(((mgmt?.from ?? 0) + (mgmt?.to ?? 0)) / 2).toBeCloseTo(0);
    expect(plan.seats.find((s) => s.id === "manager")?.angle).toBeCloseTo(0);
  });

  it("re-spreads evenly when a role or a whole zone comes or goes", () => {
    const fewer = tablePlan(FOURTEEN.filter((id) => !id.endsWith("_risk")));
    expect(fewer.zones.map((z) => z.zone)).not.toContain("risk");
    expect(fewer.step).toBeCloseTo(360 / 11);
    const more = tablePlan([...FOURTEEN, "macro_analyst"]);
    expect(more.step).toBeCloseTo(24);
    expect(more.zones.find((z) => z.zone === "analysis")?.count).toBe(5);
  });

  it("gives a role the same seat whether it is seated yet or not", () => {
    const a = tablePlan(FOURTEEN);
    const b = tablePlan([...FOURTEEN].reverse());
    expect(b.seats).toEqual(a.seats);
  });
});

describe("seat labels", () => {
  it.each([
    [8, EIGHT],
    [14, FOURTEEN],
    [20, TWENTY],
  ])("never overlap with %i roles on the desktop table", (n, roster) => {
    const plan = tablePlan(roster);
    const density = pickDensity(DESKTOP, plan, name, short, LINES);
    if (n <= 14) expect(density).toBe("full");
    if (n === 20) expect(density).not.toBe("short");
    noOverlap(DESKTOP, plan, density);
  });

  it("keeps long English names on the canvas", () => {
    const display: Record<string, string> = {
      aggressive_risk: "Aggressive Risk Debater",
      conservative_risk: "Conservative Risk Debater",
      neutral_risk: "Neutral Risk Debater",
      fundamentals_analyst: "Fundamentals Analyst",
      portfolio_manager: "Portfolio Manager",
    };
    const enName = (id: string) => i18n.word(id, display[id]);
    const plan = tablePlan(FOURTEEN);
    const density = pickDensity(DESKTOP, plan, enName, short, {
      sub: "Waiting to sit",
      speaking: "● Speaking",
    });
    expect(density).not.toBe("short");
    noOverlap(DESKTOP, plan, density, enName);
  });

  it("widens the canvas only when the names need it", () => {
    const plan = tablePlan(FOURTEEN);
    const small = desktopTable(plan, short, short, LINES);
    expect(small.density).toBe("full");
    noOverlap(small.g, plan, small.density, short);
    const wide = desktopTable(plan, name, short, LINES);
    expect(wide.density).toBe("full");
    expect(wide.g.w).toBeGreaterThan(small.g.w);
    noOverlap(wide.g, plan, wide.density);
  });

  it("uses short names above twenty roles", () => {
    const plan = tablePlan([...TWENTY, "quant_analyst"]);
    expect(pickDensity(DESKTOP, plan, name, short, LINES)).toBe("short");
  });

  it.each([
    [8, EIGHT],
    [14, FOURTEEN],
  ])("never overlap with %i short names on the phone table", (_n, roster) => {
    const plan = tablePlan(roster);
    const density = pickDensity(PHONE_TABLE, plan, short, short, {
      ...LINES,
      sub: "",
    });
    noOverlap(PHONE_TABLE, plan, density === "full" ? "names" : density, short);
  });
});
