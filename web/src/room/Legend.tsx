import { useI18n } from "../i18n";

const ZONES = [
  ["management", "sectorManagement"],
  ["analysis", "sectorAnalysis"],
  ["research", "sectorResearch"],
  ["trading", "sectorTrading"],
  ["risk", "sectorRisk"],
] as const;

/** What the rim colours mean. */
export function ZoneLegend() {
  const { t } = useI18n();
  const item = (color: string, label: string) => (
    <span key={label} className="flex items-center gap-[7px]">
      <i
        aria-hidden="true"
        className="inline-block size-[7px] rotate-45"
        style={{ background: color }}
      />
      {label}
    </span>
  );
  return (
    <section aria-label={t("roomZones")}>
      <h2 className="radar-label m-0 mb-3">ZONES</h2>
      <div className="grid grid-cols-2 gap-x-2.5 gap-y-[7px] text-xs text-[var(--r-ink2)]">
        {ZONES.map(([zone, key]) => item(`var(--zone-${zone})`, t(key)))}
        {item("var(--r-amber)", t("roomLegendSpeaking"))}
      </div>
    </section>
  );
}
