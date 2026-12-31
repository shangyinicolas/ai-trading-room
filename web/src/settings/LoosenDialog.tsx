import { ShieldAlert } from "lucide-react";
import { useEffect } from "react";
import type { Loosening } from "../api/types.gen";
import { useI18n } from "../i18n";
import { toDisplay } from "./fields";

interface Props {
  loosenings: Loosening[];
  onConfirm: () => void;
  onCancel: () => void;
}

/** Lists each loosened limit, old to new; nothing is saved until confirmed. */
export function LoosenDialog({ loosenings, onConfirm, onCancel }: Props) {
  const { t } = useI18n();
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);
  const show = (field: string, value: string) =>
    field.endsWith("_pct") ? `${toDisplay("percent", value)}%` : value;
  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[2px]">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="loosen-title"
        className="rise w-full max-w-md rounded-2xl border border-line bg-surface p-6 shadow-card"
      >
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-warn/15 text-warn">
            <ShieldAlert size={20} />
          </span>
          <h2 id="loosen-title" className="text-base font-semibold text-fg">
            {t("loosenTitle")}
          </h2>
        </div>
        <p className="mt-4 text-sm text-muted">{t("loosenBody")}</p>
        <ul className="mt-2 space-y-1.5">
          {loosenings.map((item) => (
            <li
              key={item.field}
              className="flex items-center justify-between gap-3 rounded-lg bg-surface-2 px-3 py-2 text-sm"
            >
              <span className="text-fg">{item.field.replaceAll("_", " ")}</span>
              <span className="num shrink-0 text-muted">
                {show(item.field, item.old)} →{" "}
                <span className="font-semibold text-warn">
                  {show(item.field, item.new)}
                </span>
              </span>
            </li>
          ))}
        </ul>
        <div className="mt-6 flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="min-h-11 rounded-lg border border-line px-4 text-sm text-muted hover:bg-surface-2"
          >
            {t("cancel")}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="min-h-11 rounded-lg bg-warn px-4 text-sm font-semibold text-black"
          >
            {t("confirmLoosen")}
          </button>
        </div>
      </div>
    </div>
  );
}
