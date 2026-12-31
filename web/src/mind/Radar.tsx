import { useId } from "react";
import {
  blipSize,
  dotOffset,
  type RadarLayout,
  radarLayout,
  sourceSpan,
  textWidth,
} from "./radarLayout";
import type { RadarModel, RadarRole, Sector } from "./radarModel";

export interface RadarFocus {
  /** The picked role or source, drawn with the amber target marks. */
  target: string | null;
  roles: Set<string>;
  sources: Set<string>;
}

export interface RadarProps {
  model: RadarModel;
  width: number;
  height: number;
  /** A role's name on the radar (short on small screens). */
  label: (role: RadarRole) => string;
  showCounts: boolean;
  sectorName: (sector: Sector) => string;
  /** Short name of a source for the dial. */
  sourceName: (name: string) => string;
  staleWord: string;
  core: { top: string; bottom: string; tone: "up" | "down" | "flat" };
  focus: RadarFocus | null;
  speaker: string | null;
  /** How far the shown moment is through the meeting, 0..1. */
  progress: number;
  /** Draw the sweep: only while replaying, unless motion is reduced. */
  sweep: boolean;
  onSelect: (id: string) => void;
  ariaLabel: string;
}

const ZONE: Record<Sector, string> = {
  management: "var(--zone-management)",
  risk: "var(--zone-risk)",
  trading: "var(--zone-trading)",
  research: "var(--zone-research)",
  analysis: "var(--zone-analysis)",
};
const STANCE = {
  bullish: "var(--up)",
  bearish: "var(--down)",
  neutral: "var(--subtle)",
} as const;
const MAX_DOTS = 40;

const rad = (d: number) => (d * Math.PI) / 180;

function arc(r: number, from: number, to: number, sweepFlag = 1): string {
  const x0 = Math.cos(rad(from)) * r;
  const y0 = Math.sin(rad(from)) * r;
  const x1 = Math.cos(rad(to)) * r;
  const y1 = Math.sin(rad(to)) * r;
  const large = Math.abs(to - from) > 180 ? 1 : 0;
  return `M${x0},${y0} A${r},${r} 0 ${large} ${sweepFlag} ${x1},${y1}`;
}

/** Stances of the dots drawn for a role: at most MAX_DOTS, in proportion. */
function dotStances(role: RadarRole): (keyof typeof STANCE)[] {
  const n = Math.min(MAX_DOTS, role.claims);
  if (n === 0) return [];
  const out: (keyof typeof STANCE)[] = [];
  const order = ["bullish", "bearish", "neutral"] as const;
  let given = 0;
  let seen = 0;
  for (const s of order) {
    seen += role.stances[s];
    const upto = Math.round((seen / role.claims) * n);
    for (; given < upto; given++) out.push(s);
  }
  return out;
}

/** The meeting as a radar: roles as blips in their group's sector, nearer
 * the centre the busier they are, their claims as dots, the data sources on
 * the dial and the decision in the middle. Pointer only: the page lists the
 * same roles and sources as buttons for keys and screen readers. */
export function Radar(props: RadarProps) {
  const { model, width, height, focus } = props;
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const small = Math.min(width, height) < 520;
  const R = Math.max(
    80,
    (Math.min(width, height) / 2 - (small ? 10 : 18)) / 1.17,
  );
  const font = R >= 200 ? 12.5 : R >= 160 ? 11.5 : 10.5;
  const dialFont = R >= 200 ? 11.5 : 9;
  const sectorFont = R >= 200 ? 10 : 0;

  const sourceText = (name: string, calls: number, state?: string) =>
    `${props.sourceName(name)}  ${calls}${state === "stale" && !small ? ` ${props.staleWord}` : ""}`;

  const layout: RadarLayout = radarLayout(
    model.roles.map((r) => {
      const text = props.showCounts
        ? `${props.label(r)} ${r.claims}`
        : props.label(r);
      return {
        id: r.id,
        sector: r.sector,
        activity: r.activity,
        claims: r.claims,
        label: { w: textWidth(text, font) + 2, h: font * 1.3 },
      };
    }),
    model.sources.map((s) => ({
      id: s.id,
      calls: s.calls,
      users: [...s.users].map(
        ([roleId, n]) => [`role:${roleId}`, n] as [string, number],
      ),
      labelW: textWidth(sourceText(s.name, s.calls, s.state), dialFont, {
        mono: true,
        spacing: dialFont * 0.06,
      }),
    })),
    {
      R,
      sectorLabelW: (s) =>
        sectorFont > 0
          ? textWidth(props.sectorName(s), sectorFont, {
              spacing: sectorFont * 0.25,
            })
          : 0,
    },
  );
  const { k } = layout;
  const cx = width / 2;
  const cy = height / 2;
  const dim = (on: boolean) => (focus && !on ? 0.22 : 1);
  const roleOn = (id: string) => !focus || focus.roles.has(id);
  const sourceOn = (id: string) => !focus || focus.sources.has(id);
  const sweepAngle = -90 + 360 * Math.min(1, Math.max(0, props.progress));
  const pathId = (what: string) =>
    `${uid}-${what.replace(/[^a-zA-Z0-9]/g, "_")}`;

  const roleDefs = model.roles.map((r) => ({ r, p: layout.roles.get(r.id) }));
  const target = focus?.target ? layout.roles.get(focus.target) : undefined;
  const targetSource = focus?.target
    ? layout.sources.get(focus.target)
    : undefined;
  const rimTick = R + 8 * k;
  const barR = rimTick + 3 * k;
  const at = (r: number, a: number) => ({
    x: Math.cos(rad(a)) * r,
    y: Math.sin(rad(a)) * r,
  });

  return (
    <svg
      role="img"
      aria-label={props.ariaLabel}
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="block select-none"
    >
      <defs>
        <radialGradient id={`${uid}-disc`}>
          <stop offset="0" stopColor="oklch(0.25 0.04 185)" />
          <stop offset="0.7" stopColor="oklch(0.18 0.025 190)" />
          <stop offset="1" stopColor="oklch(0.14 0.015 200)" />
        </radialGradient>
        <filter id={`${uid}-glow`} x="-50%" y="-50%" width="200%" height="200%">
          <feGaussianBlur stdDeviation={2.2 * k} result="b" />
          <feMerge>
            <feMergeNode in="b" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
        {layout.sectors.map((s) => {
          const l = layout.sectorLabels.get(s.sector);
          if (!l) return null;
          const r = R - 13 * k;
          const bottom = Math.sin(rad(l.angle)) > 0.2;
          const sp = 14;
          return (
            <path
              key={s.sector}
              id={pathId(`sec-${s.sector}`)}
              d={
                bottom
                  ? arc(r, l.angle + sp, l.angle - sp, 0)
                  : arc(r, l.angle - sp, l.angle + sp, 1)
              }
              fill="none"
            />
          );
        })}
        {model.sources.map((s) => {
          const p = layout.sources.get(s.id);
          if (!p) return null;
          const bottom = Math.sin(rad(p.angle)) > 0.05;
          const span = 70;
          return (
            <path
              key={s.id}
              id={pathId(`src-${s.id}`)}
              d={
                bottom
                  ? arc(
                      layout.dialText + 9 * k,
                      p.angle + span,
                      p.angle - span,
                      0,
                    )
                  : arc(layout.dialText, p.angle - span, p.angle + span, 1)
              }
              fill="none"
            />
          );
        })}
      </defs>

      <g transform={`translate(${cx} ${cy})`}>
        <circle
          r={R + 34 * k}
          fill="none"
          stroke="var(--r-line)"
          strokeWidth={1}
        />
        <circle
          r={R}
          fill={`url(#${uid}-disc)`}
          stroke="var(--r-cy3)"
          strokeWidth={1.2}
        />
        {layout.sectors.map((s) => {
          const edge = at(R, s.start);
          const l = layout.sectorLabels.get(s.sector);
          const on =
            !focus ||
            model.roles.some((r) => r.sector === s.sector && roleOn(r.id));
          return (
            <g key={s.sector}>
              <line
                x1={0}
                y1={0}
                x2={edge.x}
                y2={edge.y}
                stroke="var(--r-grid)"
                strokeWidth={1}
                opacity={0.6}
              />
              <path
                d={arc(R + 3, s.start + 1.2, s.end - 1.2)}
                fill="none"
                stroke={ZONE[s.sector]}
                strokeWidth={2.5}
                opacity={on ? 0.75 : 0.3}
              />
              {l && (
                <text
                  fontSize={sectorFont}
                  letterSpacing="0.25em"
                  fill={ZONE[s.sector]}
                  opacity={on ? 0.8 : 0.3}
                >
                  <textPath
                    href={`#${pathId(`sec-${s.sector}`)}`}
                    startOffset="50%"
                    textAnchor="middle"
                  >
                    {props.sectorName(s.sector)}
                  </textPath>
                </text>
              )}
            </g>
          );
        })}
        {[0.25, 0.5, 0.75].map((f, i) => (
          <circle
            key={f}
            r={R * f}
            fill="none"
            stroke="var(--r-grid)"
            strokeWidth={1}
            opacity={0.6}
            strokeDasharray={i === 1 ? undefined : "2 4"}
          />
        ))}
        {Array.from({ length: 72 }, (_, i) => {
          const a = i * 5;
          const big = a % 30 === 0;
          const p0 = at(rimTick, a);
          const p1 = at(rimTick + (big ? 6 : 3) * k, a);
          return (
            <line
              key={a}
              x1={p0.x}
              y1={p0.y}
              x2={p1.x}
              y2={p1.y}
              stroke="var(--r-cy3)"
              strokeWidth={1}
            />
          );
        })}

        {props.sweep && !focus && (
          <g transform={`rotate(${sweepAngle})`}>
            {Array.from({ length: 24 }, (_, i) => {
              const a1 = -i * 3;
              const a0 = a1 - 3;
              const p0 = at(R, a0);
              const p1 = at(R, a1);
              return (
                <path
                  // biome-ignore lint/suspicious/noArrayIndexKey: fixed wedges
                  key={i}
                  d={`M0,0 L${p0.x},${p0.y} A${R},${R} 0 0 1 ${p1.x},${p1.y}Z`}
                  fill="var(--r-cy)"
                  opacity={0.1 * (1 - i / 24) ** 2}
                />
              );
            })}
            <line
              x1={0}
              y1={0}
              x2={R}
              y2={0}
              stroke="var(--r-cy)"
              strokeWidth={1.2}
              opacity={0.7}
            />
          </g>
        )}

        {model.sources.map((s) => {
          const p = layout.sources.get(s.id);
          if (!p) return null;
          const span = sourceSpan(s.calls) * (small ? 0.75 : 1);
          const picked = focus?.target === s.id;
          const colour =
            s.state === "missing"
              ? "var(--down)"
              : s.state === "stale"
                ? "var(--r-amber)"
                : focus && sourceOn(s.id)
                  ? "var(--r-amber)"
                  : "var(--r-cy)";
          const specks = Math.min(40, s.calls);
          return (
            // biome-ignore lint/a11y/noStaticElementInteractions: pointer shortcut; the page lists sources as buttons
            <g
              key={s.id}
              opacity={sourceOn(s.id) ? 1 : 0.25}
              onClick={() => props.onSelect(s.id)}
              className="cursor-pointer"
            >
              <path
                d={arc(barR, p.angle - span / 2, p.angle + span / 2)}
                fill="none"
                stroke={colour}
                strokeWidth={(small ? 4 : 5) * Math.max(0.8, k)}
                filter={`url(#${uid}-glow)`}
              />
              <path
                d={arc(barR, p.angle - span / 2 - 4, p.angle + span / 2 + 4)}
                fill="none"
                stroke="transparent"
                strokeWidth={22}
              />
              <text
                fontFamily="var(--font-mono)"
                fontSize={dialFont}
                letterSpacing="0.06em"
                fill={
                  s.state === "missing"
                    ? "var(--down)"
                    : s.state === "stale"
                      ? "var(--r-amber)"
                      : picked
                        ? "var(--r-amber)"
                        : "var(--r-ink2)"
                }
              >
                <textPath
                  href={`#${pathId(`src-${s.id}`)}`}
                  startOffset="50%"
                  textAnchor="middle"
                >
                  {sourceText(s.name, s.calls, s.state)}
                </textPath>
              </text>
              {Array.from({ length: specks }, (_, j) => {
                const a = p.angle + (((j * 0.618034) % 1) - 0.5) * span * 1.1;
                const r = R - 3.5 * k - ((j * 0.381966) % 1) * 5 * k;
                const q = at(r, a);
                return (
                  <circle
                    // biome-ignore lint/suspicious/noArrayIndexKey: specks have no identity
                    key={j}
                    cx={q.x}
                    cy={q.y}
                    r={Math.max(0.8, 1.1 * k)}
                    fill="var(--r-cy)"
                    opacity={0.35 + ((j * 0.7548) % 1) * 0.3}
                  />
                );
              })}
            </g>
          );
        })}

        {target &&
          focus &&
          [...focus.sources].map((id) => {
            const s = layout.sources.get(id);
            if (!s) return null;
            const q = at(barR, s.angle);
            return (
              <line
                key={id}
                x1={target.x}
                y1={target.y}
                x2={q.x}
                y2={q.y}
                stroke="var(--r-amber)"
                strokeWidth={1}
                opacity={0.7}
              />
            );
          })}
        {target && (
          <line
            x1={target.x}
            y1={target.y}
            x2={0}
            y2={0}
            stroke="var(--r-amber)"
            strokeWidth={1.2}
            strokeDasharray="4 3"
          />
        )}
        {targetSource &&
          focus &&
          [...focus.roles].map((id) => {
            const p = layout.roles.get(id);
            if (!p) return null;
            const q = at(barR, targetSource.angle);
            return (
              <line
                key={id}
                x1={p.x}
                y1={p.y}
                x2={q.x}
                y2={q.y}
                stroke="var(--r-amber)"
                strokeWidth={1}
                opacity={0.7}
              />
            );
          })}

        <circle
          r={40 * k}
          fill="oklch(0.17 0.02 190)"
          stroke="var(--r-cy2)"
          strokeWidth={1}
        />
        <circle
          r={46 * k}
          fill="none"
          stroke="var(--r-cy3)"
          strokeWidth={1}
          strokeDasharray="1 3"
        />
        <text
          y={2 * k}
          textAnchor="middle"
          fontFamily="var(--font-mono)"
          fontWeight={700}
          fontSize={Math.max(10.5, 15 * k)}
          fill="var(--r-ink)"
        >
          {props.core.top}
        </text>
        <text
          y={2 * k + Math.max(11, 18 * k)}
          textAnchor="middle"
          fontWeight={600}
          fontSize={Math.max(8.5, 12 * k)}
          fill={
            props.core.tone === "up"
              ? "var(--up)"
              : props.core.tone === "down"
                ? "var(--down)"
                : "var(--r-ink2)"
          }
        >
          {props.core.bottom}
        </text>

        {roleDefs.map(({ r, p }) => {
          if (!p) return null;
          const dots = dotStances(r);
          const size = blipSize(r.claims, k);
          return (
            // biome-ignore lint/a11y/noStaticElementInteractions: pointer shortcut; the page lists roles as buttons
            <g
              key={r.id}
              opacity={dim(roleOn(r.id))}
              onClick={() => props.onSelect(r.id)}
              className="cursor-pointer"
            >
              <circle
                cx={p.x}
                cy={p.y}
                r={Math.max(p.spread + 9 * k, size + 6)}
                fill="transparent"
              />
              {dots.map((stance, j) => {
                const o = dotOffset(j, dots.length, p.spread, k);
                return (
                  <circle
                    // biome-ignore lint/suspicious/noArrayIndexKey: dots are drawn in claim order
                    key={j}
                    cx={p.x + o.x}
                    cy={p.y + o.y}
                    r={Math.max(1, 1.4 * k)}
                    fill={STANCE[stance]}
                    opacity={0.85}
                  />
                );
              })}
              {props.speaker === r.roleId && (
                <circle
                  cx={p.x}
                  cy={p.y}
                  r={size + 8 * k}
                  fill="none"
                  stroke={ZONE[r.sector]}
                  strokeWidth={1.5}
                  className="radar-ping"
                />
              )}
              <rect
                x={p.x - size / Math.SQRT2}
                y={p.y - size / Math.SQRT2}
                width={size * Math.SQRT2}
                height={size * Math.SQRT2}
                fill={ZONE[r.sector]}
                filter={`url(#${uid}-glow)`}
                transform={`rotate(45 ${p.x} ${p.y})`}
              />
            </g>
          );
        })}

        {target &&
          (() => {
            const b = target.size + 14 * k;
            const L = 6 * Math.max(0.7, k);
            return [
              [-1, -1],
              [1, -1],
              [1, 1],
              [-1, 1],
            ].map(([dx = 0, dy = 0]) => (
              <path
                key={`${dx}${dy}`}
                d={`M${target.x + dx * b},${target.y + dy * (b - L)} L${target.x + dx * b},${target.y + dy * b} L${target.x + dx * (b - L)},${target.y + dy * b}`}
                fill="none"
                stroke="var(--r-amber)"
                strokeWidth={1.5}
              />
            ));
          })()}

        {roleDefs.map(({ r, p }) => {
          if (!p || p.label.w === 0) return null;
          const b = p.label;
          const picked = focus?.target === r.id;
          const nx = Math.max(b.x, Math.min(p.x, b.x + b.w));
          const ny = Math.max(b.y, Math.min(p.y, b.y + b.h));
          return (
            // biome-ignore lint/a11y/noStaticElementInteractions: pointer shortcut; the page lists roles as buttons
            <g
              key={r.id}
              opacity={dim(roleOn(r.id))}
              onClick={() => props.onSelect(r.id)}
              className="cursor-pointer"
            >
              {p.leader && (
                <line
                  x1={p.x}
                  y1={p.y}
                  x2={nx}
                  y2={ny}
                  stroke={ZONE[r.sector]}
                  strokeWidth={1}
                  strokeDasharray="1 3"
                  opacity={0.7}
                />
              )}
              <text
                x={b.x + 1}
                y={b.y + b.h * 0.78}
                fontSize={font}
                fontWeight={r.claims > 30 ? 700 : 500}
                fill={picked ? "var(--r-amber)" : "var(--r-ink)"}
                className="radar-text-halo"
              >
                {props.label(r)}
                {props.showCounts && (
                  <tspan
                    dx={5}
                    fontFamily="var(--font-mono)"
                    fontSize={font - 1.5}
                    fontWeight={400}
                    fill="var(--r-ink3)"
                  >
                    {r.claims}
                  </tspan>
                )}
              </text>
            </g>
          );
        })}
      </g>
    </svg>
  );
}
