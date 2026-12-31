import type { MeetingOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import { localTime } from "./format";

interface Props {
  meetings: MeetingOut[];
  selected: string | null;
  onSelect: (meetingId: string) => void;
}

export function MeetingList({ meetings, selected, onSelect }: Props) {
  const { word, locale } = useI18n();
  return (
    <ul className="space-y-0.5 px-2 pb-2">
      {meetings.map((meeting) => {
        const running = meeting.status === "running";
        const active = meeting.meeting_id === selected;
        return (
          <li key={meeting.meeting_id}>
            <button
              type="button"
              onClick={() => onSelect(meeting.meeting_id)}
              className={`w-full rounded-lg px-3 py-2 text-left transition-colors ${
                active
                  ? "bg-surface-2 ring-1 ring-line ring-inset"
                  : "hover:bg-surface-2/60"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate font-mono text-sm font-semibold text-fg">
                  {meeting.symbols.join(", ")}
                </span>
                <span
                  className={`flex shrink-0 items-center gap-1 text-[11px] font-medium ${
                    running ? "text-up" : "text-subtle"
                  }`}
                >
                  {running && (
                    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-up" />
                  )}
                  {word(meeting.status)}
                </span>
              </div>
              <div className="num mt-0.5 text-[11px] text-subtle">
                {word(meeting.kind)} · {localTime(meeting.started_at, locale)}
              </div>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
