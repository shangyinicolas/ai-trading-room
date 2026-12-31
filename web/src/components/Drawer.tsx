import { X } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import { useI18n } from "../i18n";

interface Props {
  open: boolean;
  side: "left" | "right";
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** Always a drawer over the chat, even on wide screens. */
  overlay?: boolean;
}

/**
 * A side column on wide screens; on phones a drawer over the chat with a
 * backdrop, a close button and Escape to dismiss it.
 */
export function Drawer({
  open,
  side,
  title,
  onClose,
  children,
  overlay = false,
}: Props) {
  const { t } = useI18n();
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const placement = side === "left" ? "left-0 border-r" : "right-0 border-l";
  const wide = overlay ? "" : "lg:hidden";
  const column = overlay
    ? ""
    : "lg:static lg:z-auto lg:flex lg:w-80 lg:max-w-none lg:flex-col lg:shadow-none";
  return (
    <>
      {open && (
        <button
          type="button"
          aria-label={t("closeBackdrop", { title })}
          data-testid="drawer-backdrop"
          className={`fixed inset-0 z-10 bg-black/40 backdrop-blur-[2px] ${wide}`}
          onClick={onClose}
        />
      )}
      <aside
        className={`${open ? "rise fixed inset-y-0 z-20 flex w-80 max-w-[88vw] flex-col shadow-card" : "hidden"} ${placement} border-line-soft bg-surface ${column}`}
      >
        <div
          className={`flex items-center justify-between border-b border-line-soft px-4 py-3 ${wide}`}
        >
          <span className="text-sm font-semibold">{title}</span>
          <button
            type="button"
            aria-label={t("close", { title })}
            className="rounded-md p-1 text-subtle hover:bg-surface-2 hover:text-fg"
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
      </aside>
    </>
  );
}
