import { Plus } from "lucide-react";
import { useState } from "react";
import { api, type NewRoleIn } from "../api/client";
import type { FieldError } from "../api/types.gen";
import { useI18n } from "../i18n";
import { Chips, TRADING_SERVER } from "./RoleCard";

const INPUT =
  "mt-1 block w-full rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-fg outline-none focus:border-accent focus-visible:outline-none";

/** A new analyst-type role: it joins every meeting's analyst stage as a bench
 * role the manager can call in. */
export function NewRoleForm({
  models,
  servers,
  skills,
  onCreated,
  defaultOpen = false,
}: {
  models: string[];
  servers: string[];
  skills: string[];
  onCreated: () => void;
  defaultOpen?: boolean;
}) {
  const { t } = useI18n();
  const empty: NewRoleIn = {
    id: "",
    display_name: "",
    description: "",
    model: models[0] ?? "",
    prompt_text: "",
    mcp_servers: [],
    skills: [],
  };
  const [open, setOpen] = useState(defaultOpen);
  const [role, setRole] = useState<NewRoleIn>(empty);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<FieldError[]>([]);
  const set = (change: Partial<NewRoleIn>) =>
    setRole((r) => ({ ...r, ...change }));

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="mb-4 flex items-center gap-1.5 rounded-lg border border-line px-3 py-2 text-sm text-muted hover:bg-surface-2 hover:text-fg"
      >
        <Plus size={14} />
        {t("addRole")}
      </button>
    );
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setErrors([]);
    try {
      const result = await api.addRole(role);
      if (result.kind === "saved") {
        setRole(empty);
        setOpen(false);
        onCreated();
      } else if (result.kind === "invalid") {
        setErrors(result.errors);
      }
    } catch (e) {
      setErrors([
        { field: "", message: e instanceof Error ? e.message : String(e) },
      ]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      aria-label={t("addRole")}
      onSubmit={(event) => void submit(event)}
      className="mb-6 space-y-3 rounded-2xl border border-accent/30 bg-surface p-5 shadow-card"
    >
      <h2 className="text-base font-semibold text-fg">{t("addRole")}</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-xs font-medium text-muted">
          {t("roleId")}
          <input
            value={role.id}
            onChange={(e) => set({ id: e.target.value })}
            placeholder="macro_analyst"
            className={`${INPUT} font-mono`}
          />
        </label>
        <label className="text-xs font-medium text-muted">
          {t("displayName")}
          <input
            value={role.display_name}
            onChange={(e) => set({ display_name: e.target.value })}
            className={INPUT}
          />
        </label>
      </div>
      <label className="block text-xs font-medium text-muted">
        {t("description")}
        <textarea
          value={role.description}
          onChange={(e) => set({ description: e.target.value })}
          rows={2}
          className={INPUT}
        />
      </label>
      <label className="block text-xs font-medium text-muted">
        {t("model")}
        <select
          value={role.model}
          onChange={(e) => set({ model: e.target.value })}
          className={`${INPUT} font-mono`}
        >
          {models.map((model) => (
            <option key={model} value={model}>
              {model}
            </option>
          ))}
        </select>
      </label>
      <Chips
        label={t("tools")}
        options={servers.filter((s) => s !== TRADING_SERVER)}
        selected={role.mcp_servers}
        onChange={(mcp_servers) => set({ mcp_servers })}
      />
      {skills.length > 0 && (
        <Chips
          label={t("skills")}
          options={skills}
          selected={role.skills}
          onChange={(next) => set({ skills: next })}
        />
      )}
      <label className="block text-xs font-medium text-muted">
        {t("prompt")}
        <textarea
          value={role.prompt_text}
          onChange={(e) => set({ prompt_text: e.target.value })}
          rows={6}
          className={`${INPUT} font-mono text-xs`}
        />
      </label>
      {errors.length > 0 && (
        <ul className="list-disc rounded-lg bg-down/10 px-6 py-2 text-xs text-down">
          {errors.map((e) => (
            <li key={`${e.field}-${e.message}`}>
              {e.field ? `${e.field}: ${e.message}` : e.message}
            </li>
          ))}
        </ul>
      )}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={busy}
          className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-fg disabled:opacity-40"
        >
          {t("createRole")}
        </button>
        <button
          type="button"
          onClick={() => {
            setOpen(false);
            setErrors([]);
          }}
          className="rounded-lg border border-line px-4 py-2 text-sm text-muted hover:text-fg"
        >
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
