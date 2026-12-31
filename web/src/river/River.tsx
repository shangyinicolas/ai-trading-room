import type { ReactNode } from "react";
import { textWidth } from "../mind/radarLayout";
import { GEOMETRY, type PlacedNode, type RiverLayout } from "./riverLayout";
import { DECISION_COLUMN, type RiverModel, type Tone } from "./riverModel";

export const TONE_COLOUR: Record<Tone, string> = {
  bullish: "var(--v-bull)",
  bearish: "var(--v-bear)",
  neutral: "var(--v-neu)",
  data: "var(--v-data)",
};

/** The nodes a picked node is joined to, itself included. */
export function joined(model: RiverModel, picked: string | null): Set<string> {
  const out = new Set<string>();
  if (!picked) return out;
  out.add(picked);
  for (const l of model.links) {
    if (l.source === picked) out.add(l.target);
    if (l.target === picked) out.add(l.source);
  }
  return out;
}

/** Splits "Technical Analyst 75" into the name and its count. */
function parts(label: string): [string, string] {
  const m = label.match(/^(.*\S)\s+(\d+)$/);
  return m ? [m[1] ?? label, m[2] ?? ""] : [label, ""];
}

/** The river drawing: bands, bars, labels, the moderator rail and the
 * decision card's place. Every bar is also a real button for keys and
 * screen readers. */
export function River({
  model,
  layout,
  vertical,
  picked,
  onPick,
  columnNames,
  columnShort,
  moderatorName,
  moderatorLine,
  orderHint,
  skippedWord,
  ariaLabel,
  card,
}: {
  model: RiverModel;
  layout: RiverLayout;
  vertical: boolean;
  picked: string | null;
  onPick: (id: string | null) => void;
  columnNames: string[];
  /** Shorter column names for when the full one does not fit. */
  columnShort: string[];
  moderatorName: string;
  moderatorLine: string;
  orderHint: string;
  skippedWord: string;
  ariaLabel: string;
  card: ReactNode;
}) {
  const near = joined(model, picked);
  const dim = picked !== null;
  const tone = new Map(model.links.map((l) => [l.id, l.tone]));
  const bars = [...layout.nodes.values()].filter(
    (n) => n.column !== DECISION_COLUMN,
  );
  const kinds = new Map(model.nodes.map((n) => [n.id, n.kind]));
  const occupied = new Set(bars.map((n) => n.column));
  const cardNode = layout.nodes.get("decision");
  const G = GEOMETRY.across;
  const railEnd = (layout.columns[DECISION_COLUMN] ?? 0) + G.cardWidth - 20;

  const buttonBox = (n: PlacedNode) => {
    const top = n.labelY - n.fontSize - 3;
    return {
      left: Math.min(n.x, n.labelX) - 3,
      top,
      width: Math.max(n.w, n.labelWidth) + 6,
      height: n.y + n.h - top + 3,
    };
  };

  return (
    <div
      className="relative"
      style={{ width: layout.width, height: layout.height }}
    >
      <svg
        width={layout.width}
        height={layout.height}
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        role="img"
        aria-label={ariaLabel}
        className="absolute inset-0"
      >
        {!vertical && (
          <g>
            {columnNames.map((name, i) => {
              const x = layout.columns[i] ?? 0;
              const room =
                i === DECISION_COLUMN
                  ? G.cardWidth
                  : (layout.columns[i + 1] ?? x) - x - 12;
              const full = `0${i + 1}  ${name}`;
              const text =
                textWidth(full, 11, { mono: true, spacing: 1.76 }) <= room
                  ? full
                  : `0${i + 1} ${columnShort[i] ?? name}`;
              return (
                <text
                  // biome-ignore lint/suspicious/noArrayIndexKey: columns are fixed
                  key={i}
                  x={x}
                  y={28}
                  fontFamily="var(--font-mono)"
                  fontSize={11}
                  letterSpacing="0.16em"
                  fill="var(--v-ink3)"
                >
                  {text}
                </text>
              );
            })}
            {model.moderator.speeches > 0 && (
              <g opacity={dim ? 0.3 : 1}>
                <line
                  x1={layout.columns[0]}
                  x2={railEnd}
                  y1={52}
                  y2={52}
                  stroke="var(--v-edge)"
                  strokeDasharray="2 4"
                />
                {layout.columns.map((x, i) => (
                  <circle
                    // biome-ignore lint/suspicious/noArrayIndexKey: columns are fixed
                    key={i}
                    cx={x + 5}
                    cy={52}
                    r={model.moderator.columns.includes(i) ? 3.5 : 1.5}
                    fill="var(--v-host)"
                    opacity={model.moderator.columns.includes(i) ? 0.95 : 0.4}
                  />
                ))}
                <text
                  x={(layout.columns[0] ?? 0) - 10}
                  y={56}
                  textAnchor="end"
                  fontSize={12}
                  fill="var(--v-host)"
                >
                  {moderatorName}
                  <tspan
                    dx={4}
                    fontFamily="var(--font-mono)"
                    fontSize={11}
                    fill="var(--v-ink2)"
                  >
                    {model.moderator.speeches}
                  </tspan>
                </text>
              </g>
            )}
            {model.skipped.map((c) => (
              <text
                key={c}
                x={layout.columns[c]}
                y={80}
                fontSize={12}
                fill="var(--v-ink3)"
              >
                {skippedWord}
              </text>
            ))}
          </g>
        )}
        {vertical && (
          <g>
            {model.moderator.speeches > 0 && (
              <text x={16} y={22} fontSize={11.5} fill="var(--v-host)">
                {`● ${moderatorLine}`}
              </text>
            )}
            <text
              x={layout.width - 16}
              y={22}
              textAnchor="end"
              fontSize={10.5}
              fill="var(--v-ink3)"
            >
              {orderHint}
            </text>
            {model.skipped.map((c) =>
              occupied.has(c) ? null : (
                <text
                  key={c}
                  x={layout.width / 2}
                  y={(layout.columns[c] ?? 0) + 4}
                  textAnchor="middle"
                  fontSize={11}
                  fill="var(--v-ink3)"
                >
                  {`${columnNames[c] ?? ""} · ${skippedWord}`}
                </text>
              ),
            )}
          </g>
        )}

        {layout.links.map((l) => {
          const t = tone.get(l.id) ?? "neutral";
          const on = l.source === picked || l.target === picked;
          return (
            <path
              key={l.id}
              className="river-band"
              d={l.d}
              fill={TONE_COLOUR[t]}
              opacity={dim ? (on ? 0.62 : 0.05) : t === "data" ? 0.28 : 0.36}
            />
          );
        })}

        {bars.map((n) => {
          const source = kinds.get(n.id) === "source";
          const [name, count] = parts(n.label);
          return (
            <g
              key={n.id}
              opacity={!dim || near.has(n.id) ? 1 : 0.22}
              className="river-bar"
            >
              <rect
                className="river-bar"
                x={n.x}
                y={n.y}
                width={n.w}
                height={n.h}
                rx={2}
                fill={source ? "var(--v-data)" : "var(--v-ink)"}
              />
              {n.id === picked && (
                <rect
                  x={n.x - 4}
                  y={n.y - 4}
                  width={n.w + 8}
                  height={n.h + 8}
                  rx={4}
                  fill="none"
                  stroke="var(--v-ink)"
                  strokeWidth={1.2}
                />
              )}
              <text
                className="river-halo"
                x={n.labelX}
                y={n.labelY}
                fontFamily={source ? "var(--font-mono)" : undefined}
                fontSize={n.fontSize}
                fontWeight={source ? 400 : n.h > 60 ? 700 : 500}
                fill={source ? "var(--v-data)" : "var(--v-ink)"}
              >
                {name}
                {count && (
                  <tspan
                    dx={vertical ? 3 : 5}
                    fontFamily="var(--font-mono)"
                    fontSize={n.fontSize - 1.5}
                    fontWeight={400}
                    fill="var(--v-ink2)"
                  >
                    {count}
                  </tspan>
                )}
              </text>
            </g>
          );
        })}
      </svg>

      {bars.map((n) => {
        const box = buttonBox(n);
        return (
          <button
            key={n.id}
            type="button"
            aria-label={n.label}
            aria-pressed={n.id === picked}
            onClick={() => onPick(n.id === picked ? null : n.id)}
            className="absolute rounded-md outline-none focus-visible:ring-2 focus-visible:ring-[var(--v-ink)]"
            style={box}
          />
        );
      })}

      {cardNode && (
        <div
          className="absolute"
          style={
            vertical
              ? {
                  left: 16,
                  right: 16,
                  top: cardNode.y,
                  height: GEOMETRY.down.cardHeight,
                }
              : {
                  left: cardNode.x,
                  width: cardNode.w,
                  top: cardNode.y + cardNode.h / 2,
                  transform: "translateY(-50%)",
                }
          }
        >
          <div
            className="h-full transition-opacity"
            style={{ opacity: dim && !near.has("decision") ? 0.25 : 1 }}
          >
            {card}
          </div>
        </div>
      )}
    </div>
  );
}
