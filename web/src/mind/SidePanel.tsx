import { MessagesSquare, X } from "lucide-react";
import { percent } from "../components/format";
import { type Key, useI18n } from "../i18n";
import type { MindLink, MindNode } from "./graph";
import { NodeCard } from "./NodeCard";
import type { RadarModel, RadarRole, Sector } from "./radarModel";

export const SECTOR_KEY: Record<Sector, Key> = {
  management: "sectorManagement",
  risk: "sectorRisk",
  trading: "sectorTrading",
  research: "sectorResearch",
  analysis: "sectorAnalysis",
};

const MARK: Record<NonNullable<MindNode["stance"]>, [Key, string]> = {
  bullish: ["stanceMarkBullish", "text-up"],
  bearish: ["stanceMarkBearish", "text-down"],
  neutral: ["stanceMarkNeutral", "text-subtle"],
};

/** HH:MM in the viewer's time zone, as the rest of the page shows times. */
export function clock(iso: string, locale: string, seconds = false): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString(locale, {
    hour: "2-digit",
    minute: "2-digit",
    ...(seconds ? { second: "2-digit" } : {}),
    hour12: false,
  });
}

export function Tally({
  bullish,
  bearish,
  neutral,
}: {
  bullish: number;
  bearish: number;
  neutral: number;
}) {
  const { t } = useI18n();
  return (
    <div className="mt-3 grid grid-cols-3 gap-2 text-[11px] text-[var(--r-ink3)]">
      {(
        [
          [bullish, "text-up", "stanceShortBullish"],
          [bearish, "text-down", "stanceShortBearish"],
          [neutral, "text-subtle", "stanceShortNeutral"],
        ] as const
      ).map(([n, colour, key]) => (
        <div key={key}>
          <b className={`num block font-mono text-lg font-bold ${colour}`}>
            {n}
          </b>
          {t(key)}
        </div>
      ))}
    </div>
  );
}

function DecisionCard({ model }: { model: RadarModel }) {
  const { t, word } = useI18n();
  const d = model.latest;
  const others = model.decisions.filter((x) => x.symbol !== d?.symbol);
  return (
    <section className="radar-card mb-5 px-4 py-3.5">
      <p className="radar-label">{t("radarDecision")}</p>
      <p className="mt-1.5 font-mono text-3xl font-bold tracking-wide text-[var(--r-ink)]">
        {d?.symbol ?? model.symbol ?? "·"}
      </p>
      <p className="mt-0.5 text-base font-semibold text-up">
        {d ? word(d.rating) : t("radarDiscussing")}
        {d?.weight && (
          <span className="ml-2 text-sm font-normal text-[var(--r-ink2)]">
            {t("decisionWeight", { pct: percent(d.weight) })}
          </span>
        )}
      </p>
      <Tally {...model.totals} />
      {others.length > 0 && (
        <div className="mt-3 border-t border-[var(--r-line)] pt-2">
          <p className="mb-1 text-[11px] text-[var(--r-ink3)]">
            {t("radarOtherDecisions")}
          </p>
          <ul className="grid grid-cols-2 gap-x-3 gap-y-0.5 font-mono text-[11.5px]">
            {others.map((o) => (
              <li key={o.symbol} className="flex justify-between gap-2">
                <span className="text-[var(--r-ink)]">{o.symbol}</span>
                <span className="text-[var(--r-ink2)]">{word(o.rating)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export function SourceList({
  model,
  focus,
  onSelect,
}: {
  model: RadarModel;
  focus: Set<string> | null;
  onSelect: (id: string) => void;
}) {
  const { t } = useI18n();
  const sorted = [...model.sources].sort(
    (a, b) => b.calls - a.calls || (a.name < b.name ? -1 : 1),
  );
  return (
    <section>
      <p className="radar-label mb-1 flex justify-between">
        {t("radarSources")}
        <em className="not-italic text-[var(--r-ink3)]">{t("radarResults")}</em>
      </p>
      <ul>
        {sorted.map((s) => (
          <li key={s.id}>
            <button
              type="button"
              onClick={() => onSelect(s.id)}
              className={`grid min-h-11 w-full grid-cols-[10px_1fr_auto] items-center gap-2 border-b border-[var(--r-line)] text-left font-mono text-xs text-[var(--r-ink2)] hover:bg-white/5 lg:min-h-[34px] ${
                focus && !focus.has(s.id) ? "opacity-35" : ""
              }`}
            >
              <i
                className={`h-1.5 w-1.5 rounded-full ${
                  s.state === "missing"
                    ? "bg-down"
                    : s.state === "stale"
                      ? "bg-[var(--r-amber)]"
                      : "bg-[var(--r-cy)]"
                }`}
              />
              <span className="truncate">
                {s.name}
                {s.state === "stale" && (
                  <span className="ml-2 text-[var(--r-amber)]">
                    {t("sourceStale")}
                  </span>
                )}
                {s.state === "missing" && (
                  <span className="ml-2 text-down">{t("sourceMissing")}</span>
                )}
              </span>
              <b className="num font-semibold text-[var(--r-ink)]">{s.calls}</b>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function RolePanel({
  role,
  graph,
  model,
  name,
  speaking,
  timeOf,
  onPick,
  onClose,
  onTranscript,
}: {
  role: RadarRole;
  graph: { nodes: MindNode[]; links: MindLink[] };
  model: RadarModel;
  name: (roleId: string) => string;
  speaking: boolean;
  timeOf: (seq: number) => string;
  onPick: (id: string) => void;
  onClose: () => void;
  onTranscript?: (roleId: string) => void;
}) {
  const { t } = useI18n();
  const claims = graph.nodes
    .filter((n) => n.kind === "claim" && n.roleId === role.roleId)
    .reverse();
  const sources = [...role.sources]
    .sort((a, b) => b[1] - a[1])
    .map(([id, n]) => {
      const s = model.sources.find((x) => x.id === id);
      return `${s?.name ?? id} ${n}`;
    });
  return (
    <section
      aria-label={`${t("nodeRole")}: ${name(role.roleId)}`}
      className="flex min-h-0 flex-col"
    >
      <div className="radar-card is-target mb-5 px-4 py-3.5">
        <div className="flex items-start justify-between gap-2">
          <p className="font-mono text-[10.5px] font-semibold tracking-[0.22em] text-[var(--r-amber)]">
            {t("radarTarget")} · {t(SECTOR_KEY[role.sector])}
          </p>
          <button
            type="button"
            onClick={onClose}
            aria-label={t("closeDialog")}
            title={t("closeDialog")}
            className="-m-3 flex h-11 w-11 shrink-0 items-center justify-center text-[var(--r-ink3)] hover:text-[var(--r-ink)]"
          >
            <X size={15} />
          </button>
        </div>
        <h2 className="mt-1 flex items-center gap-2 text-[22px] font-bold text-[var(--r-ink)]">
          {name(role.roleId)}
          {speaking && (
            <span className="rounded-sm bg-[var(--r-cy)]/15 px-1.5 py-0.5 text-xs font-medium text-[var(--r-cy)]">
              {t("speakingNow")}
            </span>
          )}
        </h2>
        <Tally {...role.stances} />
        {sources.length > 0 && (
          <p className="mt-2.5 font-mono text-[11px] text-[var(--r-ink2)]">
            ← {sources.join(" · ")}
          </p>
        )}
        {onTranscript && (
          <button
            type="button"
            onClick={() => onTranscript(role.roleId)}
            className="mt-3 flex h-9 items-center gap-1.5 border border-[oklch(0.5_0.08_70)] px-3 text-xs font-medium text-[var(--r-amber)] transition-colors hover:bg-[oklch(0.82_0.15_70/0.1)]"
          >
            <MessagesSquare size={14} />
            {t("transcriptHerSpeeches")}
          </button>
        )}
      </div>
      <p className="radar-label mb-1 flex justify-between">
        {t("radarClaims")}
        <em className="num not-italic text-[var(--r-ink3)]">{claims.length}</em>
      </p>
      {claims.length === 0 && (
        <p className="py-2 text-sm text-[var(--r-ink3)]">
          {t("radarNoClaims")}
        </p>
      )}
      <ul className="min-h-0 overflow-y-auto">
        {claims.map((c) => {
          const [mark, colour] = MARK[c.stance ?? "neutral"];
          const time = timeOf(c.seq ?? 0);
          return (
            <li key={c.id}>
              <button
                type="button"
                onClick={() => onPick(c.id)}
                className="grid w-full grid-cols-[auto_1fr] gap-x-2 border-b border-[var(--r-line)] py-2 text-left text-[12.5px] leading-normal text-[var(--r-ink)] hover:bg-white/5"
              >
                <span
                  className={`pt-0.5 font-mono text-[10px] font-bold ${colour}`}
                >
                  {t(mark)}
                  {time && (
                    <span className="block font-normal text-[var(--r-ink3)]">
                      {time}
                    </span>
                  )}
                </span>
                <span>
                  {c.text}
                  {c.symbol && (
                    <span className="ml-2 font-mono text-[10px] text-[var(--r-ink3)]">
                      {c.symbol}
                    </span>
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** The right column: the decision and the sources when nothing is picked; a
 * picked role's claims; or what a picked source, claim or tool result says. */
export function SidePanel({
  model,
  graph,
  picked,
  name,
  speaker,
  timeOf,
  onPick,
  onClose,
  focus,
  onTranscript,
}: {
  model: RadarModel;
  graph: { nodes: MindNode[]; links: MindLink[] };
  picked: MindNode | null;
  name: (roleId: string) => string;
  speaker: string | null;
  timeOf: (seq: number) => string;
  onPick: (id: string) => void;
  onClose: () => void;
  focus: Set<string> | null;
  /** Opens the transcript on a picked role's speeches. */
  onTranscript?: (roleId: string) => void;
}) {
  if (picked?.kind === "role") {
    const role = model.roles.find((r) => r.id === picked.id);
    if (role)
      return (
        <RolePanel
          role={role}
          graph={graph}
          model={model}
          name={name}
          speaking={speaker === role.roleId}
          timeOf={timeOf}
          onPick={onPick}
          onClose={onClose}
          onTranscript={onTranscript}
        />
      );
  }
  if (picked)
    return (
      <NodeCard
        node={picked}
        graph={graph}
        name={name}
        speaking={picked.kind === "role" && picked.roleId === speaker}
        onPick={onPick}
        onClose={onClose}
      />
    );
  return (
    <>
      <DecisionCard model={model} />
      <SourceList model={model} focus={focus} onSelect={onPick} />
    </>
  );
}
