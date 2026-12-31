import { type RefObject, useEffect } from "react";
import type { Event, RolesOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import {
  ConfirmContext,
  EventItem,
  MentionContext,
  OrderLinesContext,
} from "./EventItem";
import type { OrderLines } from "./KlineChart";

interface Props {
  events: Event[];
  roles: RolesOut | null;
  isLive: boolean;
  onMention?: (roleId: string) => void;
  /** Answers a change that waits for confirmation. */
  onConfirm?: (sourceSeq: number, accept: boolean) => void;
  /** The box the transcript scrolls in: a live event scrolls it (and only
   * it) to the bottom, so the page around it stays put. */
  scrollRef?: RefObject<HTMLElement | null>;
  /** Keep the newest line in view even when not live (a replay). */
  follow?: boolean;
  /** The speech being given now, marked in amber. */
  nowSeq?: number | null;
}

export function ChatPanel({
  events,
  roles,
  isLive,
  onMention,
  onConfirm,
  scrollRef,
  follow = false,
  nowSeq = null,
}: Props) {
  const { t, word } = useI18n();
  const names = new Map(roles?.roles.map((r) => [r.id, r.display_name]) ?? []);
  const name = (id: string) =>
    id === "user"
      ? t("you")
      : id === "system"
        ? t("system")
        : word(id, names.get(id) ?? id);
  /** English names stay the source of the avatar initials. */
  const avatarName = (id: string) => names.get(id) ?? id;

  useEffect(() => {
    const box = scrollRef?.current;
    if ((isLive || follow) && events.length > 0 && box)
      box.scrollTop = box.scrollHeight;
  }, [events.length, isLive, follow, scrollRef]);

  if (events.length === 0) {
    return <p className="p-6 text-sm text-[var(--r-ink3)]">{t("noEvents")}</p>;
  }
  return (
    <OrderLinesContext.Provider value={orderLines(events)}>
      <MentionContext.Provider value={onMention}>
        <ConfirmContext.Provider value={onConfirm}>
          <div className="mx-auto flex w-full max-w-3xl flex-col px-4 py-3 sm:px-[18px]">
            {events.map((event) => (
              <EventItem
                key={event.seq}
                event={event}
                name={name}
                avatarName={avatarName}
                isLive={isLive}
                now={event.seq === nowSeq}
              />
            ))}
          </div>
        </ConfirmContext.Provider>
      </MentionContext.Provider>
    </OrderLinesContext.Provider>
  );
}

/** The latest order's limit and guide prices per symbol, for the charts. */
function orderLines(events: Event[]): Map<string, OrderLines> {
  const lines = new Map<string, OrderLines>();
  for (const event of events) {
    if (event.type !== "order_status" || !event.symbol) continue;
    const c = event.content;
    const price = (key: string) =>
      typeof c[key] === "string" ? (c[key] as string) : undefined;
    lines.set(event.symbol, {
      limit: price("limit_price_usd"),
      stop: price("guide_stop_usd"),
      target: price("guide_take_profit_usd"),
    });
  }
  return lines;
}
