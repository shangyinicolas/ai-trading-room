import { type KeyboardEvent, useId, useMemo, useState } from "react";
import type { Zone } from "../people/look";
import {
  type Density,
  labelFor,
  point,
  type TableGeometry,
  type TablePlan,
} from "./tableLayout";

export type SeatState = "speaking" | "spoke" | "silent" | "waiting";

export interface SeatInfo {
  state: SeatState;
  /** The second line: "Spoke 3", "Waiting to sit"... */
  sub: string;
}

export interface TableCard {
  title: string;
  sub: string;
  zone: Zone;
}

export interface RoundTableProps {
  g: TableGeometry;
  plan: TablePlan;
  density: Density;
  seats: Map<string, SeatInfo>;
  name: (id: string) => string;
  short: (id: string) => string;
  /** A zone's rim label; empty for none. */
  zoneLabel: (zone: Zone) => string;
  speakingWord: string;
  topic: { top: string; bottom: string | null; caption: string | null };
  cards: TableCard[];
  onTableWord: string | null;
  ariaLabel: string;
  phone: boolean;
}

const ZONE_COLOR: Record<Zone, string> = {
  management: "var(--zone-management)",
  risk: "var(--zone-risk)",
  trading: "var(--zone-trading)",
  research: "var(--zone-research)",
  analysis: "var(--zone-analysis)",
  support: "var(--zone-support)",
};

const AMBER = "var(--r-amber)";
const f = (n: number) => n.toFixed(1);

function arcPath(
  g: TableGeometry,
  r: number,
  from: number,
  to: number,
  reverse = false,
): string {
  const [x1, y1] = point(g, from, r);
  const [x2, y2] = point(g, to, r);
  const large = to - from > 180 ? 1 : 0;
  return reverse
    ? `M${f(x2)} ${f(y2)} A${r} ${r} 0 ${large} 0 ${f(x1)} ${f(y1)}`
    : `M${f(x1)} ${f(y1)} A${r} ${r} 0 ${large} 1 ${f(x2)} ${f(y2)}`;
}

function diamond(x: number, y: number, r: number): string {
  return `${f(x)},${f(y - r)} ${f(x + r)},${f(y)} ${f(x)},${f(y + r)} ${f(x - r)},${f(y)}`;
}

/** The round table from above: zone-coloured rim, seats on one circle, the
 * topic in the middle and an amber beam to whoever speaks. */
export function RoundTable(props: RoundTableProps) {
  const { g, plan, density, seats, phone } = props;
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const [hover, setHover] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const speaker =
    plan.seats.find((s) => seats.get(s.id)?.state === "speaking") ?? null;
  const lines = { sub: "", speaking: props.speakingWord };

  const ticks = useMemo(() => {
    const out: {
      x1: number;
      y1: number;
      x2: number;
      y2: number;
      long: boolean;
    }[] = [];
    for (let d = 0; d < 360; d += 5) {
      const long = d % 30 === 0;
      const [x1, y1] = point(g, d, g.rOut);
      const [x2, y2] = point(g, d, g.rOut - (long ? 9 : 4));
      out.push({ x1, y1, x2, y2, long });
    }
    return out;
  }, [g]);

  const hubR = phone ? 40 : 58;
  const cardW = phone ? 64 : 116;
  const cardH = phone ? 26 : 40;
  const cardGap = phone ? 6 : 10;
  const cardY = g.cy + (phone ? 50 : 88);

  const onKey = (id: string) => (e: KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      setPicked((p) => (p === id ? null : id));
    }
  };

  return (
    // biome-ignore lint/a11y/useSemanticElements: an SVG drawing, not a form group
    <svg
      viewBox={`0 0 ${g.w} ${g.h}`}
      role="group"
      aria-label={props.ariaLabel}
      className="block h-full w-full"
      preserveAspectRatio="xMidYMid meet"
    >
      <defs>
        <radialGradient id={`${uid}-tbl`} cx="50%" cy="50%" r="50%">
          <stop offset="0" stopColor="oklch(0.3 0.045 185)" />
          <stop offset="0.7" stopColor="oklch(0.22 0.025 200)" />
          <stop offset="1" stopColor="oklch(0.19 0.02 205)" />
        </radialGradient>
        <radialGradient
          id={`${uid}-beam`}
          gradientUnits="userSpaceOnUse"
          cx={g.cx}
          cy={g.cy}
          r={g.rS}
        >
          <stop offset="0" stopColor={AMBER} stopOpacity="0" />
          <stop offset="1" stopColor={AMBER} stopOpacity="0.38" />
        </radialGradient>
        <radialGradient id={`${uid}-glow`}>
          <stop offset="0" stopColor={AMBER} stopOpacity="0.55" />
          <stop offset="1" stopColor={AMBER} stopOpacity="0" />
        </radialGradient>
      </defs>

      <circle
        cx={g.cx}
        cy={g.cy}
        r={g.rOut}
        fill="none"
        stroke="var(--r-edge)"
      />
      {ticks.map((t) => (
        <line
          key={`${f(t.x1)}-${f(t.y1)}`}
          x1={f(t.x1)}
          y1={f(t.y1)}
          x2={f(t.x2)}
          y2={f(t.y2)}
          stroke={t.long ? "var(--r-cy3)" : "var(--r-edge)"}
        />
      ))}

      <circle cx={g.cx} cy={g.cy} r={g.rT} fill={`url(#${uid}-tbl)`} />
      {[0.72, 0.48].map((k) => (
        <circle
          key={k}
          cx={g.cx}
          cy={g.cy}
          r={g.rT * k}
          fill="none"
          stroke="var(--r-edge)"
          strokeDasharray="2 5"
        />
      ))}
      {plan.seats.map((s) => {
        const [x1, y1] = point(g, s.angle, phone ? 44 : 64);
        const [x2, y2] = point(g, s.angle, g.rT);
        return (
          <line
            key={`spoke-${s.id}`}
            x1={f(x1)}
            y1={f(y1)}
            x2={f(x2)}
            y2={f(y2)}
            stroke="var(--r-cy)"
            strokeOpacity="0.07"
          />
        );
      })}

      {plan.zones.map((z) => {
        const pad = Math.min(1.2, plan.step / 6);
        const from = z.from + pad;
        const to = z.to - pad;
        const mid = ((((from + to) / 2) % 360) + 360) % 360;
        const bottom = mid > 100 && mid < 260;
        const rr = bottom ? g.rT - (phone ? 9 : 12) : g.rT - (phone ? 15 : 20);
        const label = to - from >= 40 ? props.zoneLabel(z.zone) : "";
        return (
          <g key={z.zone} data-zone={z.zone}>
            <path
              d={arcPath(g, g.rT, from, to)}
              fill="none"
              stroke={ZONE_COLOR[z.zone]}
              strokeWidth={phone ? 2.5 : 3}
              opacity="0.9"
            />
            {label && (
              <>
                <path
                  id={`${uid}-z-${z.zone}`}
                  d={arcPath(g, rr, from + 3, to - 3, bottom)}
                  fill="none"
                />
                <text
                  fontFamily="var(--font-mono)"
                  fontSize={phone ? 8.5 : 10}
                  letterSpacing={phone ? 2 : 3}
                  fill={ZONE_COLOR[z.zone]}
                  opacity="0.85"
                >
                  <textPath
                    href={`#${uid}-z-${z.zone}`}
                    startOffset="50%"
                    textAnchor="middle"
                  >
                    {label}
                  </textPath>
                </text>
              </>
            )}
          </g>
        );
      })}

      {speaker &&
        (() => {
          const [x1, y1] = point(g, speaker.angle - 7, g.rS);
          const [x2, y2] = point(g, speaker.angle + 7, g.rS);
          const [x3, y3] = point(g, speaker.angle, g.rS);
          return (
            <g data-part="beam">
              <path
                d={`M${g.cx} ${g.cy} L${f(x1)} ${f(y1)} A${g.rS} ${g.rS} 0 0 1 ${f(x2)} ${f(y2)} Z`}
                fill={`url(#${uid}-beam)`}
              />
              <line
                x1={g.cx}
                y1={g.cy}
                x2={f(x3)}
                y2={f(y3)}
                stroke={AMBER}
                strokeOpacity="0.7"
                strokeWidth="1.2"
              />
            </g>
          );
        })()}

      <circle
        cx={g.cx}
        cy={g.cy}
        r={hubR + 8}
        fill="none"
        stroke="var(--r-cy2)"
        strokeOpacity="0.5"
        strokeDasharray="1.5 4"
      />
      <circle
        cx={g.cx}
        cy={g.cy}
        r={hubR}
        fill="var(--r-bg)"
        stroke="var(--r-cy2)"
      />
      <text
        x={g.cx}
        y={g.cy + (props.topic.bottom ? (phone ? -3 : -6) : phone ? 6 : 8)}
        textAnchor="middle"
        fontWeight="700"
        fontSize={
          props.topic.top.length > 6 ? (phone ? 13 : 18) : phone ? 17 : 24
        }
        fill="var(--r-ink)"
        letterSpacing="1"
        data-part="topic"
      >
        {props.topic.top}
      </text>
      {props.topic.bottom && (
        <text
          x={g.cx}
          y={g.cy + (phone ? 13 : 16)}
          textAnchor="middle"
          fontSize={phone ? 9.5 : 11.5}
          fill="var(--r-cy)"
        >
          {props.topic.bottom}
        </text>
      )}
      {!phone && props.topic.caption && (
        <text
          x={g.cx}
          y={g.cy + 32}
          textAnchor="middle"
          fontFamily="var(--font-mono)"
          fontSize="9.5"
          letterSpacing="2"
          fill="var(--r-ink3)"
        >
          {props.topic.caption}
        </text>
      )}

      {!phone && props.onTableWord && props.cards.length > 0 && (
        <text
          x={g.cx}
          y={cardY - 9}
          textAnchor="middle"
          fontFamily="var(--font-mono)"
          fontSize="9"
          letterSpacing="2.5"
          fill="var(--r-cy2)"
        >
          {props.onTableWord}
        </text>
      )}
      {props.cards.slice(0, 2).map((c, k) => {
        const x = k === 0 ? g.cx - cardGap / 2 - cardW : g.cx + cardGap / 2;
        return (
          <g key={c.title} data-part="table-card">
            <rect
              x={f(x)}
              y={cardY}
              width={cardW}
              height={cardH}
              fill="var(--r-bg)"
              fillOpacity="0.92"
              stroke="var(--r-edge)"
            />
            <rect
              x={f(x)}
              y={cardY}
              width="2"
              height={cardH}
              fill={ZONE_COLOR[c.zone]}
            />
            <text
              x={f(x + (phone ? 6 : 10))}
              y={cardY + (phone ? 11 : 17)}
              fontSize={phone ? 9 : 12}
              fill="var(--r-ink)"
            >
              {c.title}
            </text>
            <text
              x={f(x + (phone ? 6 : 10))}
              y={cardY + (phone ? 21 : 32)}
              fontFamily="var(--font-mono)"
              fontSize={phone ? 7.5 : 9.5}
              fill="var(--r-ink3)"
            >
              {c.sub}
            </text>
          </g>
        );
      })}

      {plan.seats.map((s) => {
        const info = seats.get(s.id) ?? { state: "silent", sub: "" };
        const [bx, by] = point(g, s.angle, g.rS);
        const speaking = info.state === "speaking";
        const focused = hover === s.id || picked === s.id;
        const label = labelFor(
          g,
          s,
          focused && density === "short" ? "names" : density,
          speaking,
          props.name,
          props.short,
          { ...lines, sub: info.sub },
        );
        const text =
          speaking || focused || density !== "short"
            ? props.name(s.id)
            : props.short(s.id);
        const zc = ZONE_COLOR[s.zone];
        const R = speaking ? (phone ? 7 : 9) : phone ? 4.6 : 6;
        const nameFill = speaking
          ? AMBER
          : info.state === "waiting"
            ? "var(--r-ink3)"
            : info.state === "silent"
              ? "var(--r-ink2)"
              : "var(--r-ink)";
        const showSub = label.subY !== label.nameY && density === "full";
        return (
          // biome-ignore lint/a11y/useSemanticElements: an SVG group cannot be a <button>
          <g
            key={s.id}
            role="button"
            tabIndex={0}
            aria-label={
              info.sub ? `${props.name(s.id)} · ${info.sub}` : props.name(s.id)
            }
            aria-pressed={picked === s.id}
            data-seat={info.state === "waiting" ? undefined : s.id}
            data-waiting-seat={info.state === "waiting" ? s.id : undefined}
            data-speaking={speaking ? "true" : undefined}
            className="cursor-pointer outline-none [&:focus-visible>.seat-focus]:opacity-100"
            onClick={() => setPicked((p) => (p === s.id ? null : s.id))}
            onKeyDown={onKey(s.id)}
            onMouseEnter={() => setHover(s.id)}
            onMouseLeave={() => setHover((h) => (h === s.id ? null : h))}
          >
            <circle
              className="seat-focus"
              cx={f(bx)}
              cy={f(by)}
              r={R + 7}
              fill="none"
              stroke="var(--r-cy)"
              opacity={picked === s.id ? 0.8 : 0}
            />
            {speaking && (
              <>
                <circle
                  cx={f(bx)}
                  cy={f(by)}
                  r={phone ? 20 : 28}
                  fill={`url(#${uid}-glow)`}
                />
                <circle
                  className="radar-ping"
                  cx={f(bx)}
                  cy={f(by)}
                  r={phone ? 12 : 16}
                  fill="none"
                  stroke={AMBER}
                  strokeOpacity="0.7"
                />
                <circle
                  cx={f(bx)}
                  cy={f(by)}
                  r={phone ? 17 : 23}
                  fill="none"
                  stroke={AMBER}
                  strokeOpacity="0.35"
                />
              </>
            )}
            <polygon
              points={diamond(bx, by, R)}
              fill={
                speaking ? AMBER : info.state === "spoke" ? zc : "var(--r-bg)"
              }
              stroke={
                speaking || info.state === "spoke"
                  ? "none"
                  : info.state === "waiting"
                    ? "var(--r-ink3)"
                    : zc
              }
              strokeWidth="1.3"
              strokeDasharray={info.state === "waiting" ? "2 2" : undefined}
            />
            <text
              className="radar-text-halo"
              x={f(label.x)}
              y={f(label.nameY)}
              textAnchor={label.anchor}
              fontSize={speaking ? g.fsBig : g.fs}
              fontWeight={speaking ? 700 : 500}
              fill={nameFill}
            >
              {text}
            </text>
            {showSub && (
              <text
                className="radar-text-halo"
                x={f(label.x)}
                y={f(label.subY)}
                textAnchor={label.anchor}
                fontSize={g.ss}
                fill={speaking ? AMBER : "var(--r-ink3)"}
              >
                {speaking ? props.speakingWord : info.sub}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}
