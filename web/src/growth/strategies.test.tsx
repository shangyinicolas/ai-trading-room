import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  StrategyLabSnapshot,
  StrategyRecord,
  WindowStats,
} from "../api/types.gen";
import { GrowthPage } from "./GrowthPage";
import { StrategyLibrarySection } from "./StrategyLibrary";

const mocks = vi.hoisted(() => ({
  reflections: vi.fn(),
  trackRecord: vi.fn(),
  strategies: vi.fn(),
  costs: vi.fn(),
}));

vi.mock("../api/client", () => ({ api: mocks }));

const SLOW = { timeout: 5000 };

const EMPTY: WindowStats = {
  start: null,
  end: null,
  days: 0,
  total_return: null,
  pool_return: null,
  spy_return: null,
  max_drawdown: null,
  avg_exposure: null,
  entries: 0,
  matured: 0,
  hits: 0,
  hit_rate: null,
  score: null,
};

function window(overrides: Partial<WindowStats> = {}): WindowStats {
  return {
    ...EMPTY,
    start: "2025-12-01",
    end: "2026-12-21",
    days: 250,
    total_return: 0.123,
    pool_return: 0.08,
    spy_return: 0.1,
    max_drawdown: 0.052,
    avg_exposure: 0.4,
    entries: 30,
    matured: 25,
    hits: 14,
    hit_rate: 0.56,
    score: 2.3,
    ...overrides,
  };
}

function record(
  id: string,
  rank: number,
  status: StrategyRecord["status"],
  overrides: Partial<StrategyRecord> = {},
): StrategyRecord {
  return {
    info: {
      id,
      name: `${id} name`,
      style: "trend",
      params: { period: 10 },
      live_since: "2026-12-22",
      summary: `${id} summary`,
      source: {
        title: `${id} script`,
        author: "someone",
        url: `https://www.tradingview.com/script/${id}/`,
      },
      differs: `${id} differs`,
    },
    status,
    rank,
    ranked_on: status === "trial" ? "backtest" : "live",
    backtest: window(),
    live: status === "trial" ? EMPTY : window({ total_return: -0.02 }),
    ...overrides,
  };
}

const SNAPSHOT: StrategyLabSnapshot = {
  computed_at: "2026-12-22T22:10:00Z",
  price_source: "test",
  cost_bps: 10,
  hit_horizon_days: 5,
  min_live_days: 40,
  min_entries: 20,
  demote_hit_rate: 0.45,
  symbols: ["AAA", "BBB"],
  skipped_symbols: ["ZZZ"],
  strategies: [
    record("supertrend", 1, "active"),
    record("macd", 2, "trial"),
    record("pmax", 3, "demoted"),
  ],
};

function section(snapshot: StrategyLabSnapshot | null) {
  return render(<StrategyLibrarySection snapshot={snapshot} />);
}

function row(name: string): HTMLElement {
  return screen.getByText(name).closest("li") as HTMLElement;
}

afterEach(cleanup);

beforeEach(() => {
  mocks.reflections.mockReset().mockResolvedValue({
    available: true,
    reason: null,
    running: false,
    reflections: [],
    roles: [],
    symbol_lessons: [],
  });
  mocks.trackRecord.mockReset().mockResolvedValue({ record: null });
  mocks.costs.mockReset().mockReturnValue(new Promise(() => {}));
  mocks.strategies.mockReset().mockResolvedValue({ snapshot: SNAPSHOT });
});

describe("strategy library", () => {
  it("lists strategies in rank order with their status", () => {
    section(SNAPSHOT);
    const items = screen.getAllByRole("listitem");
    expect(items.map((li) => within(li).getByText(/^#\d/).textContent)).toEqual(
      ["#1", "#2", "#3"],
    );
    expect(within(row("supertrend name")).getByText("Active")).toBeTruthy();
    expect(within(row("macd name")).getByText("Trial")).toBeTruthy();
    expect(
      within(row("pmax name")).getByText("Demoted, reference only"),
    ).toBeTruthy();
  });

  it("shows live and backtest numbers apart", () => {
    section(SNAPSHOT);
    const active = row("supertrend name");
    expect(within(active).getByText("-2.0%")).toBeTruthy();
    expect(within(active).getByText("+12.3%")).toBeTruthy();
    expect(within(active).getAllByText(/14 of 25/).length).toBe(2);
    const trial = row("macd name");
    expect(within(trial).getByText("No live sessions yet")).toBeTruthy();
    expect(
      within(trial).getByText(/Backtest · ranked on the backtest/),
    ).toBeTruthy();
  });

  it("names the source script and how ours differs", () => {
    section(SNAPSHOT);
    const active = row("supertrend name");
    const link = within(active).getByRole("link", {
      name: /supertrend script · someone/,
    });
    expect(link.getAttribute("href")).toBe(
      "https://www.tradingview.com/script/supertrend/",
    );
    expect(within(active).getByText(/supertrend differs/)).toBeTruthy();
    expect(within(active).getByText("supertrend summary")).toBeTruthy();
  });

  it("says the signals are never traded and lists skipped symbols", () => {
    section(SNAPSHOT);
    expect(screen.getByText(/never into orders/)).toBeTruthy();
    expect(screen.getByText(/10 bp per trade/)).toBeTruthy();
    expect(screen.getByText("No prices for ZZZ")).toBeTruthy();
  });

  it("shows the empty message without a snapshot", () => {
    section(null);
    expect(
      screen.getByText(
        "No strategy ranking yet, it is computed after the close",
      ),
    ).toBeTruthy();
  });

  it("appears on the growth page and keeps its error to itself", async () => {
    render(<GrowthPage />);
    expect(
      await screen.findByRole("region", { name: "Strategy library" }, SLOW),
    ).toBeTruthy();
    cleanup();
    mocks.strategies.mockRejectedValue(new Error("boom lab"));
    render(<GrowthPage />);
    expect(await screen.findByText(/boom lab/, {}, SLOW)).toBeTruthy();
    expect(
      screen.queryByRole("region", { name: "Strategy library" }),
    ).toBeNull();
  });
});
