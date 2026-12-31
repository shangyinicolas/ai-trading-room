import { Sparkles } from "lucide-react";
import { useI18n } from "../i18n";

/** A line under the room's header while the coach waits for approvals. */
export function GrowthBanner({
  pending,
  onOpen,
}: {
  pending: number;
  onOpen: () => void;
}) {
  const { t } = useI18n();
  if (pending <= 0) return null;
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full items-center gap-2 bg-accent/10 px-4 py-1.5 text-left text-xs text-accent hover:bg-accent/15"
    >
      <Sparkles size={13} />
      {t("pendingBanner", { n: pending })}
    </button>
  );
}
