import { X } from "lucide-react";
import { type ReactNode, useEffect, useId, useRef } from "react";
import { useI18n } from "../i18n";

/** A side sheet over the team floor: Escape or the scrim closes it, and the
 * dialog takes focus when it opens. */
export function Drawer({
  title,
  onClose,
  suspended = false,
  children,
}: {
  title: string;
  onClose: () => void;
  /** A dialog above this one is open and owns Escape. */
  suspended?: boolean;
  children: ReactNode;
}) {
  const { t } = useI18n();
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    panel.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !suspended) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, suspended]);
  return (
    <div className="fixed inset-0 z-30 flex justify-end">
      <button
        type="button"
        aria-label={t("closeDialog")}
        tabIndex={-1}
        onClick={onClose}
        className="absolute inset-0 bg-black/50 backdrop-blur-[2px]"
      />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="rise relative flex h-full w-full max-w-2xl flex-col border-l border-line bg-bg shadow-card outline-none"
      >
        <div className="flex items-center gap-3 border-b border-line-soft px-5 py-3">
          <h2 id={titleId} className="flex-1 truncate text-base font-semibold">
            {title}
          </h2>
          <button
            type="button"
            aria-label={t("closeDialog")}
            onClick={onClose}
            className="flex h-11 w-11 items-center justify-center rounded-full text-muted hover:bg-surface-2 hover:text-fg"
          >
            <X size={18} />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}
