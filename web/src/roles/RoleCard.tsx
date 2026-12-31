import { RotateCcw, Save, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { PromptOut } from "../api/types.gen";
import { RoleAvatar } from "../components/RoleAvatar";
import { useI18n } from "../i18n";
import { ConfigHistory } from "../settings/ConfigHistory";

/** A role as it is written in roles.yaml. */
export interface RoleValues {
  id: string;
  display_name: string;
  kind: string;
  model?: string | null;
  prompt?: string | null;
  mcp_servers?: string[];
  tools?: Record<string, string[]>;
  skills?: string[];
  description?: string;
}

export const TRADING_SERVER = "broker-trading";

export function Chips({
  label,
  options,
  selected,
  onChange,
}: {
  label: string;
  options: string[];
  selected: string[];
  onChange: (next: string[]) => void;
}) {
  return (
    <div>
      <div className="mb-1 text-xs font-medium text-muted">{label}</div>
      <div className="flex flex-wrap gap-1">
        {options.map((option) => {
          const on = selected.includes(option);
          return (
            <button
              key={option}
              type="button"
              aria-pressed={on}
              onClick={() =>
                onChange(
                  on
                    ? selected.filter((s) => s !== option)
                    : [...selected, option],
                )
              }
              className={`rounded-md border px-2 py-0.5 font-mono text-[11px] transition-colors ${
                on
                  ? "border-accent/50 bg-accent/15 text-accent"
                  : "border-line-soft text-subtle hover:text-fg"
              }`}
            >
              {option}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** One prompt file: edit, save locally, restore the repo default, history. */
function PromptEditor({
  promptKey,
  label,
}: {
  promptKey: string;
  label: string;
}) {
  const { t } = useI18n();
  const [prompt, setPrompt] = useState<PromptOut | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const show = (next: PromptOut) => {
    setPrompt(next);
    setText(next.text);
  };
  useEffect(() => {
    void version;
    let alive = true;
    api.prompt(promptKey).then(
      (next) => {
        if (!alive) return;
        setPrompt(next);
        setText(next.text);
      },
      (e: unknown) => alive && setError(String(e)),
    );
    return () => {
      alive = false;
    };
  }, [promptKey, version]);
  const act = async (action: () => Promise<PromptOut>) => {
    setBusy(true);
    setError(null);
    try {
      show(await action());
      setVersion((v) => v + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const id = `prompt-${promptKey}`;
  return (
    <div>
      <div className="mb-1 flex items-center gap-2">
        <label htmlFor={id} className="text-xs font-medium text-muted">
          {label}
        </label>
        {prompt?.is_custom && (
          <span className="rounded bg-violet/15 px-1.5 text-[10px] text-violet">
            {t("customPrompt")}
          </span>
        )}
      </div>
      <textarea
        id={id}
        value={text}
        onChange={(event) => setText(event.target.value)}
        rows={8}
        className="w-full resize-y rounded-lg border border-line bg-surface-2 p-3 font-mono text-xs leading-relaxed text-fg outline-none focus:border-accent focus-visible:outline-none"
      />
      {error && <p className="mt-1 text-xs text-down">{error}</p>}
      <div className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          disabled={busy || prompt === null || text === prompt.text}
          onClick={() => void act(() => api.savePrompt(promptKey, text))}
          className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-accent-fg disabled:opacity-40"
        >
          <Save size={12} />
          {t("savePrompt")}
        </button>
        <button
          type="button"
          disabled={busy || !prompt?.is_custom}
          onClick={() => void act(() => api.restorePrompt(promptKey))}
          className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-xs text-muted hover:text-fg disabled:opacity-40"
        >
          <RotateCcw size={12} />
          {t("restoreDefault")}
        </button>
      </div>
      <ConfigHistory
        target={`prompt:${promptKey}`}
        refreshKey={version}
        onRestore={(versionId) =>
          void api.rollback(versionId).then(() => setVersion((v) => v + 1))
        }
      />
    </div>
  );
}

interface Props {
  role: RoleValues;
  models: string[];
  servers: string[];
  skills: string[];
  onChange: (role: RoleValues) => void;
  /** Set for analyst roles outside the core, which can be deleted. */
  onDelete?: () => void;
}

/** One role: name, model, tools and skills (saved with all roles), and its
 * prompt (saved on its own). A code role only shows what it is. */
export function RoleCard({
  role,
  models,
  servers,
  skills,
  onChange,
  onDelete,
}: Props) {
  const { t, word } = useI18n();
  const [confirming, setConfirming] = useState(false);
  const label = word(role.id, role.display_name);
  const isCode = role.kind === "code";
  const modelOptions =
    role.model && !models.includes(role.model)
      ? [role.model, ...models]
      : models;
  return (
    <section
      aria-label={label}
      className="rounded-2xl border border-line-soft bg-surface p-5 shadow-card"
    >
      <div className="flex items-center gap-3">
        <RoleAvatar roleId={role.id} name={role.display_name} label={label} />
        <div className="min-w-0">
          <h2 className="truncate text-base font-semibold text-fg">{label}</h2>
          <p className="font-mono text-[11px] text-subtle">{role.id}</p>
        </div>
        <span className="flex-1" />
        {onDelete &&
          (confirming ? (
            <span className="flex gap-1.5">
              <button
                type="button"
                onClick={onDelete}
                className="rounded-lg bg-down px-2.5 py-1 text-xs font-semibold text-white"
              >
                {t("confirmDelete")}
              </button>
              <button
                type="button"
                onClick={() => setConfirming(false)}
                className="rounded-lg border border-line px-2.5 py-1 text-xs text-muted"
              >
                {t("cancel")}
              </button>
            </span>
          ) : (
            <button
              type="button"
              aria-label={t("deleteRole")}
              title={t("deleteRole")}
              onClick={() => setConfirming(true)}
              className="rounded-lg p-1.5 text-subtle hover:bg-down/10 hover:text-down"
            >
              <Trash2 size={15} />
            </button>
          ))}
      </div>
      {isCode ? (
        <p className="mt-4 text-sm text-muted">{t("codeRole")}</p>
      ) : (
        <div className="mt-4 space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs font-medium text-muted">
              {t("displayName")}
              <input
                value={role.display_name}
                onChange={(event) =>
                  onChange({ ...role, display_name: event.target.value })
                }
                className="mt-1 block w-full rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-fg outline-none focus:border-accent focus-visible:outline-none"
              />
            </label>
            <label className="text-xs font-medium text-muted">
              {t("model")}
              <select
                value={role.model ?? ""}
                onChange={(event) =>
                  onChange({ ...role, model: event.target.value })
                }
                className="mt-1 block w-full rounded-lg border border-line bg-surface-2 px-3 py-2 font-mono text-sm text-fg"
              >
                {modelOptions.map((model) => (
                  <option key={model} value={model}>
                    {model}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="block text-xs font-medium text-muted">
            {t("description")}
            <textarea
              value={role.description ?? ""}
              onChange={(event) =>
                onChange({ ...role, description: event.target.value })
              }
              rows={2}
              className="mt-1 block w-full resize-y rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-fg outline-none focus:border-accent focus-visible:outline-none"
            />
          </label>
          <Chips
            label={t("tools")}
            options={servers.filter((s) => s !== TRADING_SERVER)}
            selected={role.mcp_servers ?? []}
            onChange={(mcp_servers) => onChange({ ...role, mcp_servers })}
          />
          <Chips
            label={t("skills")}
            options={skills}
            selected={role.skills ?? []}
            onChange={(next) => onChange({ ...role, skills: next })}
          />
          <PromptEditor promptKey={role.id} label={t("prompt")} />
          {role.id === "research_manager" && (
            <PromptEditor
              promptKey="list_review"
              label={t("listReviewPrompt")}
            />
          )}
        </div>
      )}
    </section>
  );
}
