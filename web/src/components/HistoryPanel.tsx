import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { useI18n } from "../i18n";
import { MeetingList } from "./MeetingList";
import type { MeetingDay } from "./meetings";

interface Props {
  days: MeetingDay[];
  selected: string | null;
  onSelect: (meetingId: string) => void;
}

/** Earlier meetings, one collapsed group per New York trading day. */
export function HistoryPanel({ days, selected, onSelect }: Props) {
  const { t } = useI18n();
  const [open, setOpen] = useState<Set<string>>(new Set());
  if (days.length === 0) {
    return <p className="p-4 text-xs text-subtle">{t("noEarlierMeetings")}</p>;
  }
  const toggle = (day: string) =>
    setOpen((current) => {
      const next = new Set(current);
      if (!next.delete(day)) next.add(day);
      return next;
    });
  return (
    <div className="overflow-y-auto py-2">
      {days.map(({ day, meetings }) => (
        <div key={day}>
          <button
            type="button"
            aria-expanded={open.has(day)}
            className="flex w-full items-center gap-1.5 px-3 py-2 text-left text-sm text-muted hover:text-fg"
            onClick={() => toggle(day)}
          >
            <ChevronRight
              size={14}
              className={`transition-transform ${open.has(day) ? "rotate-90" : ""}`}
            />
            <span className="num">{`${day} (${meetings.length})`}</span>
          </button>
          {open.has(day) && (
            <MeetingList
              meetings={meetings}
              selected={selected}
              onSelect={onSelect}
            />
          )}
        </div>
      ))}
    </div>
  );
}
