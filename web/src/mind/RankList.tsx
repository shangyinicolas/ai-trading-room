import { useI18n } from "../i18n";
import type { RadarRole, Sector } from "./radarModel";

export const ZONE_VAR: Record<Sector, string> = {
  management: "var(--zone-management)",
  risk: "var(--zone-risk)",
  trading: "var(--zone-trading)",
  research: "var(--zone-research)",
  analysis: "var(--zone-analysis)",
};

/** Roles by claims (then speeches), each a button that locks the radar on
 * it: the name, a bullish, bearish and neutral bar, and the count. */
export function RankList({
  roles,
  name,
  focus,
  target,
  onSelect,
}: {
  roles: RadarRole[];
  name: (roleId: string) => string;
  /** Role node ids to show at full strength; null when nothing is picked. */
  focus: Set<string> | null;
  target: string | null;
  onSelect: (id: string) => void;
}) {
  const { t } = useI18n();
  const sorted = [...roles].sort(
    (a, b) =>
      b.claims - a.claims ||
      b.speeches - a.speeches ||
      (a.roleId < b.roleId ? -1 : 1),
  );
  const most = Math.max(1, ...sorted.map((r) => r.claims));
  return (
    <ul>
      {sorted.map((r) => {
        const on = target === r.id;
        const faded = focus !== null && !focus.has(r.id);
        return (
          <li key={r.id}>
            <button
              type="button"
              onClick={() => onSelect(r.id)}
              aria-pressed={on}
              className={`grid min-h-11 w-full lg:min-h-9 grid-cols-[3px_1fr_auto] items-center gap-x-3 border-b border-[var(--r-line)] px-1 text-left transition-[background,opacity] hover:bg-white/5 ${
                on
                  ? "bg-gradient-to-r from-[oklch(0.82_0.15_70/0.12)] to-transparent"
                  : ""
              } ${faded ? "opacity-40" : ""}`}
            >
              <span
                className="h-4 w-[3px]"
                style={{ background: ZONE_VAR[r.sector] }}
              />
              <span className="flex min-w-0 flex-col gap-1 py-1.5">
                <span className="flex items-baseline gap-2">
                  <span className="truncate text-[13.5px] text-[var(--r-ink)]">
                    {name(r.roleId)}
                  </span>
                  {r.claims === 0 && (
                    <span className="shrink-0 font-mono text-[10.5px] text-[var(--r-ink3)]">
                      {t("radarSpeeches", { n: r.speeches })}
                    </span>
                  )}
                </span>
                <span
                  className="flex h-[3px] gap-px"
                  style={{
                    width: `${r.claims > 0 ? 18 + (82 * r.claims) / most : 18}%`,
                  }}
                >
                  {r.claims === 0 ? (
                    <i className="flex-1 bg-[var(--r-line)]" />
                  ) : (
                    (
                      [
                        ["bullish", "var(--up)"],
                        ["bearish", "var(--down)"],
                        ["neutral", "var(--subtle)"],
                      ] as const
                    ).map(([s, colour]) =>
                      r.stances[s] > 0 ? (
                        <i
                          key={s}
                          style={{ flex: r.stances[s], background: colour }}
                        />
                      ) : null,
                    )
                  )}
                </span>
              </span>
              <span
                className={`num font-mono text-xs font-semibold ${
                  on ? "text-[var(--r-amber)]" : "text-[var(--r-ink2)]"
                }`}
              >
                {r.claims}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
