import { type ReactNode, useEffect, useState } from "react";
import { useI18n } from "../i18n";
import { type FieldKind, fromDisplay, movePoint, toDisplay } from "./fields";

interface Props {
  group: string;
  field: string;
  /** Schema path (`*` for a chosen name) ; the field name
   * when it is a top-level setting. */
  path?: string;
  kind: FieldKind;
  /** Help from the backend's field description. */
  description?: string;
  value: unknown;
  /** Missing for a read-only value. */
  onChange?: (value: unknown) => void;
  error?: string;
  /** Allowed words of a select or a choice list. */
  choices?: string[];
  range?: { min?: string; max?: string };
  /** How and when a change takes effect, shown beside the name. */
  badge?: ReactNode;
  /** The name shown instead of the field name (a map entry's own name). */
  title?: string;
  /** Read-only because the file alone may change it, with the reason. */
  locked?: string;
  highlight?: boolean;
}

/** One setting: name and help on the left, its value on the right. */
export function FieldInput({
  group,
  field,
  path,
  kind,
  description,
  value,
  onChange,
  error,
  choices,
  range,
  badge,
  title,
  locked,
  highlight,
}: Props) {
  const { t } = useI18n();
  const [text, setText] = useState(() => toDisplay(kind, value));
  // Re-sync only when the value changed from outside (a reload or a reset):
  // "2.0" already means 0.02, so keep what is being typed.
  useEffect(
    () =>
      setText((current) =>
        String(fromDisplay(kind, current)) === String(value)
          ? current
          : toDisplay(kind, value),
      ),
    [kind, value],
  );
  const id = `field-${group}-${path ?? field}`;
  const readOnly = onChange === undefined || locked !== undefined;
  const edit = (next: string) => {
    setText(next);
    onChange?.(fromDisplay(kind, next));
  };
  const picked = Array.isArray(value) ? (value as string[]) : [];
  const toggle = (word: string) =>
    onChange?.(
      picked.includes(word)
        ? picked.filter((p) => p !== word)
        : [...picked, word],
    );
  const bound = (limit: string | undefined) =>
    limit === undefined
      ? "..."
      : kind === "percent"
        ? `${movePoint(limit, 2) ?? limit}%`
        : limit;
  return (
    <div
      id={id}
      data-field-path={`${group}.${path ?? field}`}
      className={`grid gap-2 border-b border-line-soft py-3 sm:grid-cols-[1fr_14rem] sm:gap-6 ${
        highlight ? "rounded-lg bg-accent/10 ring-1 ring-accent" : ""
      }`}
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <label
            htmlFor={`${id}-input`}
            className="text-sm font-medium text-fg"
          >
            {title ?? field.replaceAll("_", " ")}
          </label>
          {badge}
        </div>
        {description && (
          <p className="mt-0.5 text-xs leading-relaxed text-muted">
            {description}
          </p>
        )}
        {range !== undefined && (
          <p className="mt-0.5 text-[11px] text-muted">
            {t("rangeText", { min: bound(range.min), max: bound(range.max) })}
          </p>
        )}
        {locked !== undefined && (
          <p className="mt-1 text-xs text-muted">{locked}</p>
        )}
        <p className="mt-0.5 font-mono text-[11px] text-muted">
          {title ?? field}
        </p>
        {error && <p className="mt-1 text-xs text-down">{error}</p>}
      </div>
      <div className="flex items-center sm:justify-end">
        {kind === "boolean" ? (
          <button
            id={`${id}-input`}
            type="button"
            role="switch"
            aria-checked={value === true}
            disabled={readOnly}
            onClick={() => onChange?.(!(value === true))}
            className={`relative h-6 w-11 rounded-full transition-colors after:absolute after:-inset-y-2.5 after:inset-x-0 after:content-[''] disabled:opacity-60 ${
              value === true ? "bg-accent" : "bg-surface-3"
            }`}
          >
            <span
              className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${
                value === true ? "left-[22px]" : "left-0.5"
              }`}
            />
          </button>
        ) : kind === "select" ? (
          <select
            id={`${id}-input`}
            disabled={readOnly}
            value={value === null || value === undefined ? "" : String(value)}
            onChange={(event) => onChange?.(event.target.value)}
            className="min-h-11 w-full rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-fg disabled:opacity-60"
          >
            {(choices ?? []).map((word) => (
              <option key={word} value={word}>
                {word}
              </option>
            ))}
          </select>
        ) : kind === "choice-list" ? (
          <div id={`${id}-input`} className="flex flex-wrap gap-1.5">
            {(choices ?? []).map((word) => (
              <button
                key={word}
                type="button"
                aria-pressed={picked.includes(word)}
                disabled={readOnly}
                onClick={() => toggle(word)}
                className={`min-h-11 rounded-full border px-3 text-sm disabled:opacity-60 ${
                  picked.includes(word)
                    ? "border-accent bg-accent/15 text-fg"
                    : "border-line text-muted"
                }`}
              >
                {word}
              </button>
            ))}
          </div>
        ) : (
          <div
            className={`flex min-h-11 w-full items-center rounded-lg border bg-surface-2 px-3 focus-within:border-accent ${
              error ? "border-down" : "border-line"
            }`}
          >
            <input
              id={`${id}-input`}
              type={kind === "time" ? "time" : "text"}
              inputMode={
                kind === "text" || kind === "string-list" || kind === "time"
                  ? undefined
                  : "decimal"
              }
              readOnly={readOnly}
              value={text}
              onChange={(event) => edit(event.target.value)}
              className="num min-w-0 flex-1 bg-transparent py-2 text-right text-sm text-fg outline-none focus-visible:outline-none"
            />
            {kind === "percent" && (
              <span className="pl-1 text-sm text-muted">%</span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
