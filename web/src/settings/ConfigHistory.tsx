import { History, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ConfigVersionOut } from "../api/types.gen";
import { localTime } from "../components/format";
import { useI18n } from "../i18n";

interface Props {
  /** A group name, or prompt:<key>. */
  target: string;
  /** Changes after each save, so the list reloads. */
  refreshKey: unknown;
  onRestore: (versionId: number) => void;
}

/** Earlier saves of one file; each can be undone. */
export function ConfigHistory({ target, refreshKey, onRestore }: Props) {
  const { t, locale } = useI18n();
  const [versions, setVersions] = useState<ConfigVersionOut[] | null>(null);
  useEffect(() => {
    void refreshKey;
    let alive = true;
    api.configHistory(target).then(
      (list) => alive && setVersions(list),
      () => alive && setVersions([]),
    );
    return () => {
      alive = false;
    };
  }, [target, refreshKey]);
  return (
    <details className="mt-6 rounded-2xl border border-line-soft bg-surface/80 shadow-card">
      <summary className="flex min-h-11 cursor-pointer items-center gap-2 px-4 py-2.5 text-sm text-muted hover:text-fg">
        <History size={14} />
        {t("historyTitle")}
        {versions && versions.length > 0 && (
          <span className="num text-muted">({versions.length})</span>
        )}
      </summary>
      <ul className="border-t border-line-soft">
        {versions?.length === 0 && (
          <li className="px-4 py-3 text-xs text-muted">{t("noHistory")}</li>
        )}
        {versions?.map((version) => (
          <li
            key={version.version_id}
            className="flex items-center gap-3 border-b border-line-soft px-4 py-2 last:border-b-0"
          >
            <div className="min-w-0 flex-1">
              <div className="num text-xs text-fg">
                {localTime(version.saved_at, locale)}
              </div>
              <div className="truncate font-mono text-[11px] text-muted">
                {version.changes.join(", ") || "—"}
              </div>
            </div>
            <button
              type="button"
              onClick={() => onRestore(version.version_id)}
              className="flex min-h-11 shrink-0 items-center gap-1 rounded-lg border border-line px-3 text-xs text-fg hover:bg-surface-2"
            >
              <RotateCcw size={11} />
              {t("restoreBefore")}
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}
