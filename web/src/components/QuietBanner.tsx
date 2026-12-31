import { Moon } from "lucide-react";
import type { ScheduleTodayOut } from "../api/types.gen";
import { useI18n } from "../i18n";

/** One line when today's pre-market meeting was replaced by the manager's
 * quiet check, so the user sees why no meeting ran. */
export function QuietBanner({ today }: { today: ScheduleTodayOut | null }) {
  const { t } = useI18n();
  const job = today?.premarket;
  if (job?.status !== "quiet") return null;
  return (
    <p className="flex items-center gap-2 bg-surface-2/60 px-4 py-1.5 text-xs text-muted">
      <Moon size={13} />
      {t("quietBanner", { reason: job.reason ?? "" })}
    </p>
  );
}
