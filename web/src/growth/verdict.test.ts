import { describe, expect, it } from "vitest";
import type { TrackRecord } from "../api/types.gen";
import { tally, verdictOf } from "./verdict";

describe("verdictOf", () => {
  it("calls a role better only when the whole range is above a coin flip", () => {
    expect(verdictOf(0.52, 0.7)).toBe("better");
    expect(verdictOf(0.3, 0.48)).toBe("worse");
    expect(verdictOf(0.4, 0.6)).toBe("unclear");
  });

  it("treats a range touching 50% as unclear", () => {
    expect(verdictOf(0.5, 0.7)).toBe("unclear");
    expect(verdictOf(0.3, 0.5)).toBe("unclear");
  });

  it("is unclear without a range", () => {
    expect(verdictOf(undefined, undefined)).toBe("unclear");
    expect(verdictOf(null, 0.9)).toBe("unclear");
  });
});

const outcome = (status: string[] | undefined, value: number | null) => ({
  meeting_id: "m",
  made_at: "2026-12-01T00:00:00Z",
  entry_day: "2026-12-02",
  label: "x",
  signal: 1,
  returns: [value],
  relative: [value],
  ...(status ? { status } : {}),
});

describe("tally", () => {
  it("counts scored calls, better roles, pending and missing at one horizon", () => {
    const stats = (low: number, high: number) => ({
      horizon_days: 5,
      directional: 10,
      hits: 6,
      hit_rate: 0.6,
      matured: 10,
      mean_bull_rel: null,
      mean_bear_rel: null,
      spread: null,
      ic: null,
      enough: true,
      hit_low: low,
      hit_high: high,
    });
    const record: TrackRecord = {
      computed_at: "2026-12-16T08:00:00Z",
      horizons: [5],
      min_sample: 8,
      price_source: "test",
      skipped_symbols: [],
      roles: [
        {
          role_id: "a",
          kind: "analyst",
          calls: 4,
          horizons: [stats(0.55, 0.8)],
          symbols: [
            {
              symbol: "AAA",
              calls: 4,
              horizons: [],
              outcomes: [
                outcome(undefined, 0.01),
                outcome(["missing"], null),
                outcome(["pending"], null),
                outcome(undefined, null),
              ],
            },
          ],
        },
        {
          role_id: "b",
          kind: "analyst",
          calls: 2,
          horizons: [stats(0.3, 0.7)],
          symbols: [],
        },
      ],
    };
    expect(tally(record, 0)).toEqual({
      scored: 20,
      better: 1,
      pending: 2,
      missing: 1,
    });
  });
});
