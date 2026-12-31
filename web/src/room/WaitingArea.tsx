import { useI18n } from "../i18n";
import { zoneOf } from "../people/look";
import { PHONE, useMedia } from "./useMedia";

/** The bench outside the door: roles the manager may call in, with when
 * they were called, the next one marked. A column section beside the table;
 * a row on phones. */
export function WaitingArea({
  waiting,
  next,
  calledAt = {},
  roleName,
  compact,
}: {
  waiting: string[];
  next: string | null;
  /** When the manager called each role in ("08:42"). */
  calledAt?: Record<string, string>;
  /** A role's name as shown. */
  roleName?: (id: string) => string;
  /** Force the row on or off; by default it follows the width. */
  compact?: boolean;
}) {
  const { t, word } = useI18n();
  const narrow = useMedia(PHONE);
  const phone = compact ?? narrow;
  return (
    <aside
      aria-label={t("waitingArea")}
      data-compact={phone ? "true" : "false"}
      className={phone ? "flex items-center gap-3 px-4 py-2" : "flex flex-col"}
    >
      <h2
        className={`radar-label m-0 flex justify-between ${phone ? "shrink-0" : "mb-3"}`}
      >
        <span>{phone ? t("waitingArea") : "WAITING"}</span>
        {!phone && (
          <span className="num text-[var(--r-amber)]">{waiting.length}</span>
        )}
      </h2>
      {waiting.length === 0 ? (
        <p className="m-0 text-xs text-[var(--r-ink3)]">{t("waitingNone")}</p>
      ) : (
        <ul
          className={`m-0 flex list-none gap-2 p-0 ${
            phone ? "min-w-0 flex-1 overflow-x-auto" : "flex-col"
          }`}
        >
          {waiting.map((id) => {
            const isNext = id === next;
            const called = calledAt[id];
            return (
              <li
                key={id}
                data-role={id}
                data-next={isNext ? "true" : undefined}
                className="flex shrink-0 items-center gap-2.5 border border-dashed border-[oklch(0.42_0.04_185)] bg-[oklch(0.17_0.02_200/0.7)] px-[11px] py-[9px]"
              >
                <span
                  aria-hidden="true"
                  className="size-2 shrink-0 rotate-45 border-[1.3px]"
                  style={{ borderColor: `var(--zone-${zoneOf(id)})` }}
                />
                <span className="truncate text-[13.5px] text-[var(--r-ink)]">
                  {(roleName ?? word)(id)}
                </span>
                <span
                  className={`num ml-auto shrink-0 pl-2 font-mono text-[10.5px] ${
                    isNext && !called
                      ? "text-[var(--r-amber)]"
                      : "text-[var(--r-ink3)]"
                  }`}
                >
                  {called
                    ? t("roomCalledAt", { time: called })
                    : t(isNext ? "waitingNext" : "waitingQueued")}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {!phone && (
        <p className="mt-2.5 mb-0 text-[11.5px] leading-relaxed text-[var(--r-ink3)]">
          {t("roomWaitingHint")}
        </p>
      )}
    </aside>
  );
}
