import { useMemo, useRef } from "react";
import type { Event } from "../api/types.gen";
import { textWidth } from "./radarLayout";
import type { TimelineMark } from "./radarModel";

/** Where each event sits along the timeline, 0..1: by time, or by order when
 * the events carry no spread of times. */
export function eventPositions(events: Event[]): number[] {
  const times = events.map((e) => Date.parse(e.at));
  const t0 = times[0] ?? 0;
  const t1 = times.at(-1) ?? 0;
  if (!(t1 > t0) || times.some((t) => Number.isNaN(t)))
    return events.map((_, i) =>
      events.length > 1 ? i / (events.length - 1) : 0,
    );
  return times.map((t) => Math.min(1, Math.max(0, (t - t0) / (t1 - t0))));
}

/** The number of events shown when the timeline is pressed at `fraction`:
 * every event at or before that point. */
export function cursorAt(positions: number[], fraction: number): number {
  let lo = 0;
  let hi = positions.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if ((positions[mid] ?? 0) <= fraction) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** The replay timeline: a histogram of events over time, marked where
 * phases (or symbols) start; pressing or dragging on it scrubs. A focused
 * role's own events show amber. The slider for keys sits inside, hidden. */
export function Timeline({
  events,
  cursor,
  width,
  height,
  marks,
  markLabel,
  highlight,
  onSeek,
  sliderLabel,
  compact,
}: {
  events: Event[];
  cursor: number;
  width: number;
  height: number;
  marks: TimelineMark[];
  markLabel: (mark: TimelineMark) => string;
  /** Role id whose events stand out. */
  highlight: string | null;
  onSeek: (cursor: number) => void;
  sliderLabel: string;
  compact: boolean;
}) {
  const positions = useMemo(() => eventPositions(events), [events]);
  const dragging = useRef(false);
  const bins = Math.max(8, Math.floor(width / (compact ? 6 : 7)));
  const counts = useMemo(() => {
    const all = new Array<number>(bins).fill(0);
    const mine = new Array<number>(bins).fill(0);
    const firstIndex = new Array<number>(bins).fill(Number.POSITIVE_INFINITY);
    positions.forEach((f, i) => {
      const b = Math.min(bins - 1, Math.floor(f * bins));
      all[b] = (all[b] ?? 0) + 1;
      if (highlight && events[i]?.sender === highlight)
        mine[b] = (mine[b] ?? 0) + 1;
      firstIndex[b] = Math.min(firstIndex[b] ?? i, i);
    });
    return { all, mine, firstIndex };
  }, [positions, bins, highlight, events]);
  const most = Math.max(1, ...counts.all);
  const base = height - (compact ? 16 : 20);
  const top = 6;
  const bw = width / bins;
  const cursorX =
    cursor <= 0
      ? 0
      : (positions[Math.min(cursor, positions.length) - 1] ?? 0) * width;

  const seekAt = (clientX: number, el: Element) => {
    const box = el.getBoundingClientRect();
    if (box.width <= 0) return;
    const f = Math.min(1, Math.max(0, (clientX - box.left) / box.width));
    onSeek(f >= 1 ? events.length : cursorAt(positions, f));
  };

  let lastEnd = Number.NEGATIVE_INFINITY;
  const labelled = marks.map((m) => {
    const x = (positions[m.index] ?? 0) * width;
    const text = markLabel(m);
    const w = textWidth(text, compact ? 9 : 10.5);
    const show = x + 4 >= lastEnd + 6 && x + 4 + w <= width;
    if (show) lastEnd = x + 4 + w;
    return { m, x, text, show };
  });

  return (
    <div
      className="relative h-full w-full touch-none rounded-sm focus-within:outline focus-within:outline-2 focus-within:outline-[var(--r-cy)]"
      onPointerDown={(e) => {
        dragging.current = true;
        e.currentTarget.setPointerCapture?.(e.pointerId);
        seekAt(e.clientX, e.currentTarget);
      }}
      onPointerMove={(e) => {
        if (dragging.current) seekAt(e.clientX, e.currentTarget);
      }}
      onPointerUp={() => {
        dragging.current = false;
      }}
      onPointerCancel={() => {
        dragging.current = false;
      }}
    >
      <svg
        width={width}
        height={height}
        aria-hidden="true"
        className="absolute inset-0 cursor-pointer"
      >
        {labelled.map(({ m, x, text, show }) => (
          <g key={`${m.index}-${text}`}>
            <line
              x1={x}
              y1={top}
              x2={x}
              y2={base + 4}
              stroke="var(--r-grid)"
              strokeWidth={1}
            />
            {show && (
              <text
                x={x + 4}
                y={height - (compact ? 4 : 5)}
                fontSize={compact ? 9 : 10.5}
                fill="var(--r-ink3)"
              >
                {text}
              </text>
            )}
          </g>
        ))}
        {counts.all.map((n, b) => {
          if (n === 0) return null;
          const h = (n / most) * (base - top);
          const mine = counts.mine[b] ?? 0;
          const hm = (mine / most) * (base - top);
          const played = (counts.firstIndex[b] ?? 0) < cursor;
          return (
            // biome-ignore lint/suspicious/noArrayIndexKey: bins are positions
            <g key={b}>
              <rect
                x={b * bw + 1}
                y={base - h}
                width={Math.max(1, bw - 2)}
                height={h}
                fill="var(--r-cy)"
                opacity={highlight ? 0.22 : played ? 0.55 : 0.18}
              />
              {mine > 0 && (
                <rect
                  x={b * bw + 1}
                  y={base - hm}
                  width={Math.max(1, bw - 2)}
                  height={hm}
                  fill="var(--r-amber)"
                  opacity={played ? 0.85 : 0.35}
                />
              )}
            </g>
          );
        })}
        <line
          x1={Math.min(width - 1, Math.max(1, cursorX))}
          y1={2}
          x2={Math.min(width - 1, Math.max(1, cursorX))}
          y2={base + 4}
          stroke="var(--r-cy)"
          strokeWidth={2}
        />
      </svg>
      <input
        type="range"
        min={0}
        max={events.length}
        value={cursor}
        onChange={(e) => onSeek(Number(e.target.value))}
        aria-label={sliderLabel}
        className="sr-only"
      />
    </div>
  );
}
