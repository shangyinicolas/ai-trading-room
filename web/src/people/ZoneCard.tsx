import type { Key } from "../i18n";
import { useI18n } from "../i18n";
import type { Zone } from "./look";
import { Person } from "./Person";

export type PersonState = "idle" | "meeting" | "waiting";

export interface Member {
  id: string;
  name: string;
  model: string;
  duty: string;
  state: PersonState;
}

export const ZONE_LABEL: Record<Zone, Key> = {
  analysis: "zoneAnalysis",
  research: "zoneResearch",
  trading: "zoneTrading",
  risk: "zoneRisk",
  management: "zoneManagement",
  support: "zoneSupport",
};

const STATE_LABEL: Record<PersonState, Key> = {
  idle: "stateIdle",
  meeting: "stateInMeeting",
  waiting: "stateWaiting",
};

/** One department: its people standing along a desk line. */
export function ZoneCard({
  zone,
  members,
  wide,
  onOpen,
}: {
  zone: Zone;
  members: Member[];
  wide?: boolean;
  onOpen: (id: string) => void;
}) {
  const { t } = useI18n();
  const color = `var(--zone-${zone})`;
  return (
    <section
      aria-label={t(ZONE_LABEL[zone])}
      data-zone={zone}
      className={`flex flex-col gap-3 rounded-2xl border bg-surface/80 p-4 shadow-card ${
        wide ? "min-[900px]:col-span-2" : ""
      }`}
      style={{ borderColor: `color-mix(in oklch, ${color} 45%, transparent)` }}
    >
      <h2 className="text-sm font-semibold text-fg">{t(ZONE_LABEL[zone])}</h2>
      <ul
        className="flex flex-1 flex-wrap items-end justify-around gap-x-2 gap-y-4 border-b-[3px] pb-3"
        style={{ borderColor: color }}
      >
        {members.map((m) => (
          <li key={m.id} className="w-36">
            <button
              type="button"
              onClick={() => onOpen(m.id)}
              className="flex min-h-11 w-full flex-col items-center gap-1 rounded-xl px-2 py-2 text-center transition-colors hover:bg-surface-2"
            >
              <Person roleId={m.id} dimmed={m.state === "meeting"} />
              <span className="text-sm font-semibold text-fg">{m.name}</span>
              <span className="font-mono text-[11px] text-muted">
                {m.model}
              </span>
              {m.duty && (
                <span className="line-clamp-2 text-xs text-muted">
                  {m.duty}
                </span>
              )}
              <span
                data-testid={`status-${m.id}`}
                className="mt-1 rounded-full border px-2 py-0.5 text-[11px] font-medium text-fg"
                style={{
                  borderColor: `color-mix(in oklch, ${color} 60%, transparent)`,
                }}
              >
                {t(STATE_LABEL[m.state])}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
