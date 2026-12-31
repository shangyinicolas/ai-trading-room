import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Event } from "../api/types.gen";
import { ChatPanel } from "./ChatPanel";
import { chartSeries } from "./KlineChart";

const made = vi.hoisted(() => ({
  series: [] as {
    kind: string;
    data: unknown[];
    lines: { price: number; title: string }[];
  }[],
}));

vi.mock("lightweight-charts", () => {
  const series = (kind: string) => {
    const entry = {
      kind,
      data: [] as unknown[],
      lines: [] as { price: number; title: string }[],
    };
    made.series.push(entry);
    return {
      setData: (data: unknown[]) => {
        entry.data = data;
      },
      createPriceLine: (line: { price: number; title: string }) => {
        entry.lines.push(line);
      },
      priceScale: () => ({ applyOptions: () => {} }),
    };
  };
  return {
    ColorType: { Solid: "solid" },
    createChart: () => ({
      addCandlestickSeries: () => series("candles"),
      addHistogramSeries: () => series("volume"),
      addLineSeries: () => series("line"),
      timeScale: () => ({ fitContent: () => {} }),
      applyOptions: () => {},
      remove: () => {},
    }),
  };
});

afterEach(() => {
  cleanup();
  made.series = [];
});

const CONTENT = {
  interval: "1d",
  source: "yfinance",
  as_of: "2026-11-19T00:00:00Z",
  bars: [
    {
      day: "2026-11-17",
      open: "10",
      high: "12",
      low: "9",
      close: "11",
      volume: 100,
    },
    {
      day: "2026-11-18",
      open: "11",
      high: "13",
      low: "10",
      close: "10.5",
      volume: 200,
    },
  ],
  sma20: [{ day: "2026-11-18", value: "10.75" }],
  sma50: [],
  atr_usd: "1.5",
};

function event(
  seq: number,
  type: Event["type"],
  content: Record<string, unknown>,
): Event {
  return {
    meeting_id: "m",
    seq,
    at: "2026-11-19T13:00:00Z",
    sender: type === "chart" ? "system" : "execution",
    type,
    symbol: "NVDA",
    decision_id: null,
    parent_seq: null,
    content,
  };
}

describe("chartSeries", () => {
  it("maps recorded bars to candles, volume and averages", () => {
    const series = chartSeries(CONTENT);
    expect(series.candles[1]).toEqual({
      time: "2026-11-18",
      open: 11,
      high: 13,
      low: 10,
      close: 10.5,
    });
    expect(series.volume.map((v) => v.value)).toEqual([100, 200]);
    expect(series.volume[0]?.color).not.toEqual(series.volume[1]?.color); // up vs down day
    expect(series.averages).toEqual([
      { label: "SMA20", points: [{ time: "2026-11-18", value: 10.75 }] },
      { label: "SMA50", points: [] },
    ]);
  });
});

describe("chart in the chat", () => {
  it("draws the recorded candles and the order's limit, stop and target", () => {
    render(
      <ChatPanel
        roles={null}
        isLive={false}
        events={[
          event(1, "chart", CONTENT),
          event(2, "order_status", {
            status: "queued",
            side: "buy",
            qty: "3",
            limit_price_usd: "10.6",
            guide_stop_usd: "7.6",
            guide_take_profit_usd: "15.1",
          }),
        ]}
      />,
    );
    expect(screen.getByText(/NVDA daily/)).toBeTruthy();
    const candles = made.series.find((s) => s.kind === "candles");
    expect(candles?.data).toHaveLength(2);
    expect(candles?.lines.map((l) => [l.title, l.price])).toEqual([
      ["Limit", 10.6],
      ["Stop", 7.6],
      ["Target", 15.1],
    ]);
  });
});
