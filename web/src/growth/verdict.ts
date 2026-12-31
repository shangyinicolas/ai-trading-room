import type { TrackRecord } from "../api/types.gen";

export type Verdict = "better" | "worse" | "unclear";

const COIN_FLIP = 0.5;

/** Better or worse than a coin flip only when the whole likely range says so. */
export function verdictOf(
  low: number | null | undefined,
  high: number | null | undefined,
): Verdict {
  if (low == null || high == null) return "unclear";
  if (low > COIN_FLIP) return "better";
  if (high < COIN_FLIP) return "worse";
  return "unclear";
}

export interface Tally {
  scored: number;
  better: number;
  pending: number;
  missing: number;
}

/** The headline counts at one horizon (index into `record.horizons`). */
export function tally(record: TrackRecord, index: number): Tally {
  const days = record.horizons[index];
  let scored = 0;
  let better = 0;
  let pending = 0;
  let missing = 0;
  for (const role of record.roles) {
    const stats = role.horizons.find((h) => h.horizon_days === days);
    scored += stats?.matured ?? 0;
    if (stats?.enough && verdictOf(stats.hit_low, stats.hit_high) === "better")
      better += 1;
    for (const symbol of role.symbols) {
      for (const outcome of symbol.outcomes) {
        const value = outcome.relative[index] ?? outcome.returns[index];
        if (value != null) continue;
        if (outcome.status?.[index] === "missing") missing += 1;
        else pending += 1;
      }
    }
  }
  return { scored, better, pending, missing };
}
