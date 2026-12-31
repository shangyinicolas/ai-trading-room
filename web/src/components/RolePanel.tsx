import type { RolesOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import { RoleAvatar } from "./RoleAvatar";

interface Props {
  roles: RolesOut | null;
  meetingKind: string | null;
  speaking: string[];
  /** Clicking a role puts @role in the message box. */
  onMention?: (roleId: string) => void;
}

export function RolePanel({ roles, meetingKind, speaking, onMention }: Props) {
  const { t, word } = useI18n();
  if (roles === null) return null;
  const present = meetingKind
    ? new Set(roles.meetings[meetingKind] ?? [])
    : null;
  return (
    <ul className="space-y-1.5 p-3">
      {roles.roles.map((role) => {
        const isAbsent = present !== null && !present.has(role.id);
        const isSpeaking = speaking.includes(role.id);
        const label = word(role.id, role.display_name);
        return (
          <li
            key={role.id}
            data-absent={String(isAbsent)}
            data-speaking={String(isSpeaking)}
            className={`rounded-xl border px-3 py-2.5 transition-colors ${
              isSpeaking
                ? "border-accent/60 bg-accent/8"
                : "border-transparent hover:border-line-soft hover:bg-surface-2"
            } ${isAbsent ? "opacity-40" : ""}`}
          >
            <button
              type="button"
              aria-label={`@${role.display_name}`}
              title={`@${label}`}
              disabled={!onMention}
              className="flex w-full min-w-0 items-center gap-2.5 text-left"
              onClick={() => onMention?.(role.id)}
            >
              <RoleAvatar
                roleId={role.id}
                name={role.display_name}
                label={label}
              />
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-1.5">
                  <span className="truncate text-sm font-medium text-fg">
                    {label}
                  </span>
                  {isSpeaking && (
                    <span className="h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-accent" />
                  )}
                </span>
                <span className="block truncate font-mono text-[10px] text-subtle">
                  {role.kind === "code" ? t("code") : role.model}
                </span>
              </span>
            </button>
            {role.mcp_servers.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1 pl-11">
                {role.mcp_servers.map((server) => (
                  <span
                    key={server}
                    className="rounded-md border border-line-soft px-1.5 text-[11px] text-muted"
                  >
                    {server}
                  </span>
                ))}
              </div>
            )}
            {role.skills.length > 0 && (
              <div className="mt-1 pl-11 text-[11px] text-subtle">
                {t("skills")}: {role.skills.join(", ")}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
