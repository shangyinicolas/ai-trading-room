import { type ReactNode, useMemo } from "react";
import { useI18n } from "../i18n";
import { shortName } from "../mind/SpherePage";
import type { Zone } from "../people/look";
import type { Topic } from "./agendaModel";
import {
  RoundTable,
  type SeatInfo,
  type SeatState,
  type TableCard,
} from "./RoundTable";
import type { RoomState } from "./roomState";
import { stageName } from "./stageNames";
import { desktopTable, PHONE_TABLE, tablePlan } from "./tableLayout";
import { PHONE, useMedia } from "./useMedia";

export interface StageProps {
  /** The meeting's name, for screen readers. */
  title: string;
  /** Everyone with a seat this meeting, seated or not yet. */
  roster: string[];
  state: RoomState;
  /** Speeches per role so far. */
  counts: Map<string, number>;
  /** A finished meeting shown in full: unseated roles did not attend. */
  ended: boolean;
  topic: Topic | null;
  /** Shown in the middle when there is no symbol yet (the meeting kind). */
  fallbackTopic: string;
  cards: TableCard[];
  /** "00:42": how long the speaker has been talking. */
  speakerFor: string | null;
  /** A role's name as shown. */
  roleName?: (id: string) => string;
  /** Force the phone layout on or off; by default it follows the width. */
  compact?: boolean;
  /** The status line under the table. */
  footer?: ReactNode;
  /** The phone's top-right corner (the waiting chip). */
  corner?: ReactNode;
}

const ZONE_CODE: Record<Zone, string> = {
  management: "MGMT",
  risk: "RISK",
  trading: "TRADING",
  research: "RESEARCH",
  analysis: "ANALYSIS",
  support: "SUPPORT",
};

function EmptyMessage() {
  const { t } = useI18n();
  return (
    <div
      role="status"
      className="radar-card pointer-events-none flex flex-col items-center gap-1 px-5 py-3 text-center"
    >
      <p className="m-0 text-sm font-semibold text-[var(--r-ink)]">
        {t("roomEmpty")}
      </p>
      <p className="m-0 text-xs text-[var(--r-ink3)]">{t("roomEmptyHint")}</p>
    </div>
  );
}

/** The meeting room: a round table seen from above, everyone on one ring,
 * the topic in the middle. */
export function Stage({
  title,
  roster,
  state,
  counts,
  ended,
  topic,
  fallbackTopic,
  cards,
  speakerFor,
  roleName,
  compact,
  footer,
  corner,
}: StageProps) {
  const i18n = useI18n();
  const { t, word } = i18n;
  const narrow = useMedia(PHONE);
  const phone = compact ?? narrow;
  const plan = useMemo(() => tablePlan(roster), [roster]);
  const name = roleName ?? ((id: string) => word(id));
  const short = (id: string) => shortName(name(id));
  const speaker = state.speaker;
  // biome-ignore lint/correctness/useExhaustiveDependencies: names follow the roles
  const { g, density } = useMemo(
    () =>
      phone
        ? { g: PHONE_TABLE, density: "names" as const }
        : desktopTable(plan, name, short, {
            sub: t("seatWaiting"),
            speaking: t("seatSpeaking"),
          }),
    [phone, plan, roleName],
  );
  const seated = new Set(state.seated);
  const seats = new Map<string, SeatInfo>();
  for (const s of plan.seats) {
    const n = counts.get(s.id) ?? 0;
    const st: SeatState =
      s.id === speaker
        ? "speaking"
        : !seated.has(s.id)
          ? "waiting"
          : n > 0
            ? "spoke"
            : "silent";
    const sub =
      st === "speaking"
        ? t("seatSpeaking")
        : st === "waiting"
          ? t(ended ? "seatAbsent" : "seatWaiting")
          : st === "spoke"
            ? t("seatSpoke", { n })
            : t("seatSilent");
    seats.set(s.id, { state: st, sub });
  }
  const zoneLabel = (z: Zone) => ZONE_CODE[z];
  const topicView = topic
    ? {
        top: topic.symbol,
        bottom:
          topic.n > 0
            ? phone
              ? `${topic.i}/${topic.n}`
              : t("roomTopicProgress", { i: topic.i, n: topic.n })
            : topic.stage
              ? stageName(topic.stage, i18n)
              : null,
        caption: t("roomTopic"),
      }
    : { top: fallbackTopic || "—", bottom: null, caption: null };
  const seatedCount = plan.seats.filter((s) => seated.has(s.id)).length;
  const waitingCount = plan.seats.length - seatedCount;
  const empty = plan.seats.length === 0 || state.seated.length === 0;

  const table = (
    <RoundTable
      g={g}
      plan={plan}
      density={density}
      seats={seats}
      name={phone ? short : name}
      short={short}
      zoneLabel={zoneLabel}
      speakingWord={t("seatSpeaking")}
      topic={topicView}
      cards={cards}
      onTableWord={t("roomOnTable")}
      ariaLabel={t("seatsLabel")}
      phone={phone}
    />
  );

  if (phone) {
    return (
      <section
        aria-label={title}
        data-compact="true"
        className="relative w-full shrink-0"
      >
        {plan.seats.length > 0 && (
          <div className="num absolute top-2 left-3.5 z-[2] font-mono text-[10px] text-[var(--r-ink3)]">
            {t("roomSeated", { n: seatedCount, total: plan.seats.length })}
          </div>
        )}
        {corner && (
          <div className="absolute top-2 right-3.5 z-[2]">{corner}</div>
        )}
        <div className="mx-auto aspect-[390/330] max-h-[40dvh] w-full">
          {table}
        </div>
        {empty && (
          <div className="absolute inset-0 flex items-center justify-center">
            <EmptyMessage />
          </div>
        )}
      </section>
    );
  }

  return (
    <section
      aria-label={title}
      data-compact="false"
      className="relative flex h-full min-h-[420px] w-full flex-col"
    >
      <div className="pointer-events-none absolute top-[18px] left-6 z-[2] flex max-w-[45%] flex-col gap-1">
        <span className="radar-label text-[var(--r-amber)]">
          {t("roomOnAir")}
        </span>
        <span className="truncate text-[15px] font-bold text-[var(--r-ink)]">
          {speaker ? name(speaker) : "—"}
          {speaker && speakerFor && (
            <span className="ml-1 font-mono text-[11px] font-normal text-[var(--r-ink3)]">
              · {speakerFor}
            </span>
          )}
        </span>
      </div>
      <div className="num pointer-events-none absolute top-[18px] right-6 z-[2] text-right font-mono text-[11px] leading-[1.7] tracking-[0.1em] text-[var(--r-ink3)]">
        {plan.seats.length > 0 &&
          t("roomSeated", { n: seatedCount, total: plan.seats.length })}
        {waitingCount > 0 && !ended && (
          <>
            <br />
            {t("roomWaitingCount", { n: waitingCount })}
          </>
        )}
      </div>
      <div className="relative min-h-0 flex-1 px-4 pt-3">
        {table}
        {empty && (
          <div className="absolute inset-0 flex items-center justify-center">
            <EmptyMessage />
          </div>
        )}
      </div>
      {footer}
    </section>
  );
}
