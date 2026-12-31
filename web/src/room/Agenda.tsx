import { useI18n } from "../i18n";
import { type AgendaStep, SYMBOLS_STEP, type Topic } from "./agendaModel";
import type { StageState } from "./roomState";
import { stageName } from "./stageNames";

/** "08:30" in the viewer's time zone, as the transcript writes times. */
export function clock(at: string | null, locale: string): string {
  if (!at) return "";
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString(locale, {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

const NODE: Record<StageState, string> = {
  done: "bg-[var(--r-cy2)]",
  now: "bg-[var(--r-amber)] shadow-[0_0_0_4px_oklch(0.82_0.15_70/0.18),0_0_12px_var(--r-amber)]",
  todo: "border border-[var(--r-ink3)] bg-[var(--r-bg)]",
  skipped: "border border-[var(--r-ink3)] bg-[var(--r-bg)]",
};

function useDetail(topic: Topic | null, symbolCount: number) {
  const i18n = useI18n();
  return (step: AgendaStep): string | null => {
    if (step.id === "list_review" && symbolCount > 0)
      return i18n.t("agendaSymbols", { n: symbolCount });
    if (step.id === SYMBOLS_STEP && topic) {
      const at = i18n.t("agendaSymbolAt", {
        symbol: topic.symbol,
        i: topic.i,
        n: topic.n || "?",
      });
      return step.state === "now" && topic.stage
        ? `${at} · ${stageName(topic.stage, i18n)}`
        : at;
    }
    return null;
  };
}

function stepName(id: string, i18n: ReturnType<typeof useI18n>): string {
  return stageName(id === SYMBOLS_STEP ? "list_round" : id, i18n);
}

/** The meeting's steps top to bottom, with times; the current one in amber. */
export function Agenda({
  steps,
  topic,
  symbolCount,
}: {
  steps: AgendaStep[];
  topic: Topic | null;
  symbolCount: number;
}) {
  const i18n = useI18n();
  const { t, locale } = i18n;
  const detail = useDetail(topic, symbolCount);
  const done = steps.filter((s) => s.state === "done").length;
  return (
    <section aria-label={t("agenda")} className="flex flex-col">
      <h2 className="radar-label m-0 mb-3 flex justify-between">
        <span>AGENDA</span>
        <span className="num text-[var(--r-ink3)]">
          {done} / {steps.length}
        </span>
      </h2>
      <ol className="relative m-0 list-none p-0 before:absolute before:top-2.5 before:bottom-5 before:left-[5px] before:w-px before:bg-[var(--r-edge)]">
        {steps.map((s) => {
          const d = detail(s);
          return (
            <li
              key={s.id}
              data-state={s.state}
              aria-current={s.state === "now" ? "step" : undefined}
              className="relative grid grid-cols-[22px_1fr_auto] items-start pt-[7px] pb-[11px]"
            >
              <span
                aria-hidden="true"
                className={`relative mt-[5px] size-[11px] scale-[0.8] rotate-45 ${NODE[s.state]}`}
              />
              <div className="min-w-0">
                <div
                  className={`text-sm ${
                    s.state === "now"
                      ? "font-bold text-[var(--r-amber)]"
                      : s.state === "done"
                        ? "text-[var(--r-ink2)]"
                        : "text-[var(--r-ink3)]"
                  } ${s.state === "skipped" ? "line-through" : ""}`}
                >
                  {stepName(s.id, i18n)}
                </div>
                {d && (
                  <div
                    className={`num mt-0.5 truncate font-mono text-[10.5px] ${
                      s.state === "now"
                        ? "text-[oklch(0.72_0.11_75)]"
                        : "text-[var(--r-ink3)]"
                    }`}
                  >
                    {d}
                  </div>
                )}
              </div>
              <span className="num mt-0.5 font-mono text-[11.5px] text-[var(--r-ink3)]">
                {s.state === "skipped"
                  ? t("agendaSkipped")
                  : clock(s.at, locale) || "—"}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/** The agenda on one line, for phones. */
export function AgendaStrip({
  steps,
  topic,
}: {
  steps: AgendaStep[];
  topic: Topic | null;
}) {
  const i18n = useI18n();
  return (
    <nav
      aria-label={i18n.t("roomAgendaStrip")}
      className="flex h-9 shrink-0 items-center gap-1.5 overflow-x-auto border-y border-[var(--r-line)] bg-[var(--r-panel)] px-4 text-[11.5px] text-[var(--r-ink3)]"
    >
      {steps.map((s, k) => {
        const name = stepName(s.id, i18n);
        const text =
          s.id === SYMBOLS_STEP && s.state === "now" && topic && topic.n > 0
            ? `${name} ${topic.i}/${topic.n}`
            : name;
        return (
          <span key={s.id} className="contents">
            {k > 0 && (
              <span className="h-px min-w-1.5 flex-1 bg-[var(--r-edge)]" />
            )}
            <span
              data-state={s.state}
              className={`flex items-center gap-1.5 whitespace-nowrap ${
                s.state === "now" ? "font-bold text-[var(--r-amber)]" : ""
              }`}
            >
              <i
                aria-hidden="true"
                className={`inline-block size-1.5 rotate-45 ${NODE[s.state]}`}
              />
              {text}
            </span>
          </span>
        );
      })}
    </nav>
  );
}
