import { useRef } from "react";
import { barPosition, cursorAtPosition } from "./riverModel";

/** x of a bar position (segment units) given the segment bounds. */
export function positionX(bounds: number[], position: number): number {
  const seg = Math.min(bounds.length - 2, Math.max(0, Math.floor(position)));
  const a = bounds[seg] ?? 0;
  const b = bounds[seg + 1] ?? a;
  return a + (b - a) * Math.min(1, Math.max(0, position - seg));
}

/** The bar position (segment units) at x. */
export function xPosition(bounds: number[], x: number): number {
  const first = bounds[0] ?? 0;
  const last = bounds.at(-1) ?? first;
  if (x <= first) return 0;
  if (x >= last) return bounds.length - 1;
  for (let s = 0; s < bounds.length - 1; s++) {
    const a = bounds[s] ?? 0;
    const b = bounds[s + 1] ?? a;
    if (x <= b) return s + (b > a ? (x - a) / (b - a) : 0);
  }
  return bounds.length - 1;
}

/** The replay bar: one segment per stage, lined up under the river's
 * columns; pressing or dragging scrubs, and a range input serves keys. */
export function ReplayBar({
  segments,
  cursor,
  bounds,
  width,
  height,
  labels,
  skipped,
  counter,
  onSeek,
  sliderLabel,
  compact,
}: {
  segments: number[];
  cursor: number;
  /** Segment edges in x, one more than there are segments. */
  bounds: number[];
  width: number;
  height: number;
  labels: string[];
  /** Segments whose stage was skipped. */
  skipped: number[];
  counter: string;
  onSeek: (cursor: number) => void;
  sliderLabel: string;
  compact: boolean;
}) {
  const dragging = useRef(false);
  const total = segments.length;
  const y = compact ? height / 2 - 6 : 30;
  const x0 = bounds[0] ?? 0;
  const x1 = bounds.at(-1) ?? width;
  const head = positionX(bounds, barPosition(segments, cursor));
  const seek = (clientX: number, el: Element) => {
    const box = el.getBoundingClientRect();
    onSeek(cursorAtPosition(segments, xPosition(bounds, clientX - box.left)));
  };
  return (
    <div
      className="absolute inset-0 touch-none"
      onPointerDown={(e) => {
        dragging.current = true;
        e.currentTarget.setPointerCapture?.(e.pointerId);
        seek(e.clientX, e.currentTarget);
      }}
      onPointerMove={(e) => {
        if (dragging.current) seek(e.clientX, e.currentTarget);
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
        <line
          x1={x0}
          x2={x1}
          y1={y}
          y2={y}
          stroke="var(--v-edge)"
          strokeWidth={3}
          strokeLinecap="round"
        />
        {head > x0 && (
          <line
            x1={x0}
            x2={head}
            y1={y}
            y2={y}
            stroke="var(--v-ink)"
            strokeWidth={3}
            strokeLinecap="round"
          />
        )}
        {!compact &&
          bounds.slice(1, -1).map((x, i) => (
            <line
              // biome-ignore lint/suspicious/noArrayIndexKey: segments are fixed
              key={i}
              x1={x}
              x2={x}
              y1={y - 6}
              y2={y + 6}
              stroke="var(--v-bg)"
              strokeWidth={2}
            />
          ))}
        {!compact &&
          labels.map((label, i) => (
            <text
              // biome-ignore lint/suspicious/noArrayIndexKey: segments are fixed
              key={i}
              x={(bounds[i] ?? 0) + 4}
              y={y + 22}
              fontSize={11}
              fill={skipped.includes(i) ? "var(--v-edge)" : "var(--v-ink3)"}
            >
              {label}
            </text>
          ))}
        <circle
          cx={Math.max(x0, head)}
          cy={y}
          r={compact ? 6 : 7}
          fill="var(--v-ink)"
        />
        <text
          x={x1}
          y={compact ? y + 20 : y - 12}
          textAnchor="end"
          fontFamily="var(--font-mono)"
          fontSize={compact ? 10 : 11}
          fill={compact ? "var(--v-ink3)" : "var(--v-ink2)"}
        >
          {counter}
        </text>
      </svg>
      <input
        type="range"
        min={0}
        max={total}
        step={1}
        value={cursor}
        aria-label={sliderLabel}
        onChange={(e) => onSeek(Number(e.target.value))}
        onPointerDown={(e) => e.stopPropagation()}
        className="sr-only"
      />
    </div>
  );
}
