// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PortfolioOut, SymbolPnlOut } from "../api/types.gen";
import { signedMoney, signedPercent } from "../components/format";
import { PnlPage } from "./PnlPage";

const mocks = vi.hoisted(() => ({ portfolio: vi.fn() }));
vi.mock("../api/client", () => ({ api: mocks }));

const SLOW = { timeout: 10000 };

const held: SymbolPnlOut = {
  symbol: "AAA",
  is_core: false,
  qty: "1000",
  avg_cost_usd: "20.00",
  price_usd: "21.00",
  market_value_usd: "21000.00",
  weight_pct: "0.2100",
  unrealised_usd: "1000.00",
  unrealised_pct: "0.0500",
  realised_usd: "-200.00",
  total_usd: "800.00",
  total_pct: "0.0364",
  matches_fills: true,
  trades: [
    {
      at: "2026-11-03T15:00:00Z",
      side: "sell",
      qty: "100",
      price_usd: "18.00",
      realised_usd: "-200.00",
    },
    {
      at: "2026-11-02T15:00:00Z",
      side: "buy",
      qty: "1100",
      price_usd: "20.00",
      realised_usd: null,
    },
  ],
};
const sold: SymbolPnlOut = {
  ...held,
  symbol: "BBB",
  qty: "0",
  avg_cost_usd: null,
  price_usd: null,
  market_value_usd: null,
  weight_pct: null,
  unrealised_usd: "0.00",
  unrealised_pct: null,
  realised_usd: "-1600.00",
  total_usd: "-1600.00",
  total_pct: "-0.1600",
  matches_fills: false,
  trades: [],
};
const DATA: PortfolioOut = {
  available: true,
  net_usd: "-810.00",
  net_pct: "-0.0081",
  realised_usd: "-1800.00",
  unrealised_usd: "1000.00",
  llm_cost_usd: "10.00",
  capital_usd: "100000.00",
  equity_usd: "99200.00",
  cash_usd: "78200.00",
  stocks_usd: "-800.00",
  core_usd: "0.00",
  holdings: [held],
  closed: [sold],
};

const show = (data: PortfolioOut) => {
  mocks.portfolio.mockResolvedValue(data);
  render(<PnlPage />);
};

afterEach(cleanup);

describe("PnlPage", () => {
  it("shows the total, its parts and one scale for every bar", async () => {
    show(DATA);
    expect((await screen.findByTestId("pnl-total", {}, SLOW)).textContent).toBe(
      "-$810.00",
    );
    expect(screen.getByText("-0.81%")).toBeTruthy();
    expect(screen.getByText("-$1,800.00")).toBeTruthy();
    expect(screen.getByText("-$10.00")).toBeTruthy();
    const [gain, loss] = screen.getAllByTestId("gain-bar");
    expect(gain?.style.width).toBe("25%");
    expect(gain?.className).toContain("left-1/2");
    expect(loss?.style.width).toBe("50%");
    expect(loss?.className).toContain("right-1/2");
  });

  it("opens a symbol to its fills and marks outside trades", async () => {
    show(DATA);
    const holdings = await screen.findByRole("region", { name: "Holdings" });
    fireEvent.click(within(holdings).getByText("AAA"));
    expect(within(holdings).getByText(/Sell 100 @ \$18\.00/)).toBeTruthy();
    expect(within(holdings).getByText("21.0%")).toBeTruthy();
    expect(within(holdings).queryByText(/does not match/)).toBeNull();
    const closed = screen.getByRole("region", { name: "Sold" });
    expect(within(closed).getByText(/does not match/)).toBeTruthy();
  });

  it("shows no zeros while the broker does not answer", async () => {
    show({ ...DATA, available: false });
    expect(await screen.findByText(/does not answer/)).toBeTruthy();
    expect(screen.queryByTestId("pnl-total")).toBeNull();
  });

  it("says so before the first trade", async () => {
    show({ ...DATA, net_usd: "0.00", holdings: [], closed: [] });
    expect(await screen.findByText(/No trades yet/)).toBeTruthy();
    expect(screen.getByTestId("pnl-total").textContent).toBe("$0.00");
  });
});

it("puts the sign before the dollar", () => {
  expect(signedMoney("-4124.16")).toBe("-$4,124.16");
  expect(signedMoney("12.50")).toBe("+$12.50");
  expect(signedMoney("0.00")).toBe("$0.00");
  expect(signedPercent("0.0125")).toBe("+1.25%");
});
