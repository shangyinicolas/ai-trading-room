import { ArrowUp } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import type { RoleOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import { RoleAvatar } from "./RoleAvatar";

interface Props {
  roles: RoleOut[];
  disabled: boolean;
  placeholder: string;
  onSend: (text: string) => void;
  /** Text to append, e.g. "@trader " from a clicked avatar; a new nonce
   * appends again. */
  insert?: { text: string; nonce: number } | null;
}

const MENTION_AT_END = /@([\w-]*)$/;

export function MessageInput({
  roles,
  disabled,
  placeholder,
  onSend,
  insert = null,
}: Props) {
  const { t, word } = useI18n();
  const [value, setValue] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const nonce = insert?.nonce;
  const insertText = insert?.text;
  useEffect(() => {
    if (nonce === undefined || insertText === undefined) return;
    setValue((current) =>
      current === "" || current.endsWith(" ")
        ? current + insertText
        : `${current} ${insertText}`,
    );
    field.current?.focus();
  }, [nonce, insertText]);
  const typed = MENTION_AT_END.exec(value)?.[1]?.toLowerCase();
  const suggestions =
    typed === undefined
      ? []
      : roles.filter(
          (role) =>
            role.id.startsWith(typed) ||
            role.display_name.toLowerCase().startsWith(typed),
        );

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const message = value.trim();
    if (message === "" || disabled) return;
    onSend(message);
    setValue("");
  };

  return (
    <form onSubmit={submit} className="relative px-3 pt-2 pb-3 sm:px-4">
      {suggestions.length > 0 && (
        <div className="rise absolute bottom-full left-3 mb-1 flex max-w-[calc(100%-1.5rem)] flex-wrap gap-1 rounded-xl border border-line bg-surface p-1.5 shadow-card sm:left-4">
          {suggestions.map((role) => (
            <button
              key={role.id}
              type="button"
              className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-fg hover:bg-surface-2"
              onClick={() =>
                setValue(value.replace(MENTION_AT_END, `@${role.id} `))
              }
            >
              <RoleAvatar roleId={role.id} name={role.display_name} size="sm" />
              {word(role.id, role.display_name)}
            </button>
          ))}
        </div>
      )}
      <div className="flex items-center gap-2 rounded-2xl border border-line bg-surface p-1.5 pl-4 shadow-card transition-colors focus-within:border-accent/70">
        <input
          ref={field}
          className="min-w-0 flex-1 bg-transparent py-1.5 text-sm text-fg outline-none focus-visible:outline-none placeholder:text-subtle disabled:opacity-50"
          value={value}
          placeholder={placeholder}
          disabled={disabled}
          onChange={(event) => setValue(event.target.value)}
        />
        <button
          type="submit"
          disabled={disabled}
          aria-label={t("send")}
          title={t("send")}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-accent text-accent-fg transition-colors hover:bg-accent-strong disabled:opacity-40"
        >
          <ArrowUp size={18} strokeWidth={2.5} />
        </button>
      </div>
    </form>
  );
}
