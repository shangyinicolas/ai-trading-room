import { ColorType, createChart } from "lightweight-charts";
import { useEffect, useRef } from "react";
import { i18n, useI18n } from "../i18n";
import { type Theme, useDocumentTheme } from "../theme";

/** The chart event's content, recorded by the meeting (meeting/chart.py). */
interface ChartContent {
  bars?: {
    day: string;
    open: string;
    high: string;
    low: string;
    close: string;
    volume: number;
  }[];
  sma20?: { day: string; value: string }[];
  sma50?: { day: string; value: string }[];
  source?: string;
}

const UP = "#22c55e";
const DOWN = "#f43f5e";

/** Canvas colours per theme; the chart library does not read CSS variables. */
const CHART_COLOURS: Record<
  Theme,
  { text: string; grid: string; border: string; limit: string }
> = {
  dark: {
    text: "#8b93a7",
    grid: "#222838",
    border: "#2e3547",
    limit: "#e5e7eb",
  },
  light: {
    text: "#64748b",
    grid: "#eef0f4",
    border: "#dfe3ea",
    limit: "#334155",
  },
};

/** Recorded strings to chart points; display only, nothing is calculated. */
export function chartSeries(content: ChartContent) {
  const bars = content.bars ?? [];
  const average = (points: { day: string; value: string }[] | undefined) =>
    (points ?? []).map((p) => ({ time: p.day, value: Number(p.value) }));
  return {
    candles: bars.map((b) => ({
      time: b.day,
      open: Number(b.open),
      high: Number(b.high),
      low: Number(b.low),
      close: Number(b.close),
    })),
    volume: bars.map((b) => ({
      time: b.day,
      value: b.volume,
      color: Number(b.close) >= Number(b.open) ? `${UP}66` : `${DOWN}66`,
    })),
    averages: [
      { label: "SMA20", points: average(content.sma20) },
      { label: "SMA50", points: average(content.sma50) },
    ],
  };
}

export interface OrderLines {
  limit?: string;
  stop?: string;
  target?: string;
}

const AVERAGE_COLOURS = ["#38bdf8", "#f59e0b"];

export function KlineChart({
  content,
  lines,
}: {
  content: ChartContent;
  lines: OrderLines | undefined;
}) {
  const box = useRef<HTMLDivElement>(null);
  const { t } = useI18n();
  const theme = useDocumentTheme();
  const limitTitle = t("chartLimit");
  const stopTitle = t("chartStop");
  const targetTitle = t("chartTarget");
  const limit = lines?.limit;
  const stop = lines?.stop;
  const target = lines?.target;

  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const series = chartSeries(content);
    const colours = CHART_COLOURS[theme];
    const chart = createChart(element, {
      height: 260,
      localization: { locale: i18n.locale },
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: colours.text,
        fontFamily: "Inter Variable, system-ui, sans-serif",
      },
      grid: {
        vertLines: { color: colours.grid },
        horzLines: { color: colours.grid },
      },
      rightPriceScale: { borderColor: colours.border },
      timeScale: { borderColor: colours.border },
    });
    const candles = chart.addCandlestickSeries({
      upColor: UP,
      downColor: DOWN,
      wickUpColor: UP,
      wickDownColor: DOWN,
      borderVisible: false,
    });
    candles.setData(series.candles);
    const volume = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "volume",
    });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    volume.setData(series.volume);
    series.averages.forEach((average, index) => {
      const line = chart.addLineSeries({
        color: AVERAGE_COLOURS[index],
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        title: average.label,
      });
      line.setData(average.points);
    });
    const marks: [string | undefined, string, string][] = [
      [limit, limitTitle, colours.limit],
      [stop, stopTitle, DOWN],
      [target, targetTitle, UP],
    ];
    for (const [price, title, color] of marks) {
      if (price !== undefined) {
        candles.createPriceLine({
          price: Number(price),
          color,
          lineWidth: 1,
          lineStyle: 2,
          axisLabelVisible: true,
          title,
        });
      }
    }
    chart.timeScale().fitContent();
    const resize = () => chart.applyOptions({ width: element.clientWidth });
    window.addEventListener("resize", resize);
    resize();
    return () => {
      window.removeEventListener("resize", resize);
      chart.remove();
    };
  }, [content, limit, stop, target, theme, limitTitle, stopTitle, targetTitle]);

  return <div ref={box} className="w-full" />;
}
