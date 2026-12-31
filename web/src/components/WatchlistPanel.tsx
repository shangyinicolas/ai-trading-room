import { Play, RefreshCw, Undo2 } from "lucide-react";
import { useState } from "react";
import type {
  ListChangeOut,
  ListEntryOut,
  WatchlistOut,
} from "../api/types.gen";
import { useI18n } from "../i18n";
import { localTime } from "./format";

interface Props {
  list: WatchlistOut | null;
  /** Each returns an error message, or null on success. */
  onStart: () => Promise<string | null>;
  onSeed: () => Promise<string | null>;
  onUndo: (changeId: number) => Promise<string | null>;
}

function Entry({ entry }: { entry: ListEntryOut }) {
  const { t } = useI18n();
  return (
    <li className="rounded-lg px-2 py-1.5 hover:bg-surface-2">
      <div className="flex items-center gap-2">
        <span className="font-mono text-sm font-semibold text-fg">
          {entry.symbol}
        </span>
        {entry.sector && (
          <span className="truncate text-[11px] text-subtle">
            {entry.sector}
          </span>
        )}
        {entry.held && (
          <span className="ml-auto rounded-md bg-up/15 px-1.5 text-[11px] font-medium text-up">
            {t("held")}
          </span>
        )}
      </div>
      <p className="mt-0.5 text-xs leading-snug text-muted">{entry.reason}</p>
    </li>
  );
}

function Group({ title, entries }: { title: string; entries: ListEntryOut[] }) {
  if (entries.length === 0) return null;
  return (
    <div className="mt-2">
      <h3 className="px-2 pb-1 text-[11px] font-semibold tracking-wide text-subtle uppercase">
        {title}
      </h3>
      <ul>
        {entries.map((entry) => (
          <Entry key={entry.symbol} entry={entry} />
        ))}
      </ul>
    </div>
  );
}

function Change({
  change,
  onUndo,
}: {
  change: ListChangeOut;
  onUndo: (changeId: number) => void;
}) {
  const { t, locale } = useI18n();
  return (
    <li className="flex items-start gap-2 px-2 py-1.5 text-xs">
      <div className="min-w-0 flex-1">
        <span
          className={`font-mono font-semibold ${
            change.action === "add" ? "text-up" : "text-down"
          }`}
        >
          {change.action === "add" ? "+" : "-"} {change.symbol}
        </span>{" "}
        <span className="text-muted">{change.reason}</span>
        <div className="num text-subtle">
          {change.source} · {localTime(change.created_at, locale)}
        </div>
      </div>
      {change.undoable && (
        <button
          type="button"
          className="flex items-center gap-1 rounded-md border border-line px-2 py-0.5 text-muted hover:bg-surface-2 hover:text-fg"
          onClick={() => onUndo(change.change_id)}
        >
          <Undo2 size={12} />
          {t("undo")}
        </button>
      )}
    </li>
  );
}

export function WatchlistPanel({ list, onStart, onSeed, onUndo }: Props) {
  const { t } = useI18n();
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<string | null>) => {
    setBusy(true);
    setError(await action());
    setBusy(false);
  };

  const entries = list?.entries ?? [];
  return (
    <section
      aria-label={t("considerationList")}
      className="m-3 rounded-xl border border-line-soft bg-bg/40 p-2"
    >
      <div className="flex items-center justify-between px-2 pt-1">
        <h2 className="text-sm font-semibold text-fg">
          {t("considerationList")}
        </h2>
        <span className="num rounded-md bg-surface-2 px-1.5 py-0.5 text-[11px] font-medium text-muted">
          {`${t("breadth")} ${list?.breadth == null ? "—" : Math.round(list.breadth)}`}
        </span>
      </div>
      {list && !list.scheduler_on && (
        <p className="mx-2 mt-2 rounded-lg bg-warn/10 px-2 py-1.5 text-xs text-warn">
          {t("schedulerOff")}
        </p>
      )}
      {entries.length === 0 ? (
        <p className="px-2 py-3 text-xs text-subtle">{t("noList")}</p>
      ) : (
        <>
          <Group
            title={t("etfs")}
            entries={entries.filter((e) => e.kind === "etf")}
          />
          <Group
            title={t("stocks")}
            entries={entries.filter((e) => e.kind !== "etf")}
          />
        </>
      )}
      <div className="space-y-2 px-1 pt-3 pb-1">
        <button
          type="button"
          disabled={busy}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent py-2 text-sm font-semibold text-accent-fg transition-colors hover:bg-accent-strong disabled:opacity-50"
          onClick={() => void run(onStart)}
        >
          <Play size={14} fill="currentColor" />
          {t("startPremarket")}
        </button>
        {confirming ? (
          <div className="flex gap-2">
            <button
              type="button"
              className="flex-1 rounded-lg bg-down py-1.5 text-xs font-semibold text-white"
              onClick={() => {
                setConfirming(false);
                void run(onSeed);
              }}
            >
              {t("confirmReplace")}
            </button>
            <button
              type="button"
              className="flex-1 rounded-lg border border-line py-1.5 text-xs text-muted hover:bg-surface-2"
              onClick={() => setConfirming(false)}
            >
              {t("keepList")}
            </button>
          </div>
        ) : (
          <button
            type="button"
            disabled={busy}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-line py-1.5 text-xs text-muted transition-colors hover:bg-surface-2 hover:text-fg disabled:opacity-50"
            onClick={() => setConfirming(true)}
          >
            <RefreshCw size={12} />
            {t("regenerate")}
          </button>
        )}
        {error && <p className="text-xs text-down">{error}</p>}
      </div>
      {list && list.changes.length > 0 && (
        <details className="pt-1">
          <summary className="cursor-pointer px-2 py-1 text-xs text-subtle hover:text-muted">
            {t("changes", { count: list.changes.length })}
          </summary>
          <ul>
            {list.changes.map((change) => (
              <Change
                key={change.change_id}
                change={change}
                onUndo={(id) => void run(() => onUndo(id))}
              />
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
