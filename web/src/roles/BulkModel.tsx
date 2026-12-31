import { Layers } from "lucide-react";
import { useState } from "react";
import { useI18n } from "../i18n";
import type { RoleValues } from "./RoleCard";

const PROVIDER_NAMES: Record<string, string> = {
  anthropic: "Claude",
  openai: "OpenAI",
  gemini: "Gemini",
  deepseek: "DeepSeek",
};

/** Models grouped by provider, providers in a fixed order. */
function byProvider(
  models: string[],
  providers: Record<string, string>,
): [string, string[]][] {
  const groups = new Map<string, string[]>();
  for (const model of models) {
    const provider = providers[model] ?? "anthropic";
    groups.set(provider, [...(groups.get(provider) ?? []), model]);
  }
  const order = Object.keys(PROVIDER_NAMES);
  return [...groups].sort(
    ([a], [b]) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99),
  );
}

/** One model for many LLM roles at once; code roles have no model. Apply
 * puts it in the draft and saves the roles in one go, so it waits until
 * other unsaved edits are saved or undone instead of sending them along. */
export function BulkModel({
  roles,
  models,
  providers,
  busy,
  dirty,
  onApply,
}: {
  roles: RoleValues[];
  models: string[];
  providers: Record<string, string>;
  busy: boolean;
  /** Other edits are unsaved; applying would save them too. */
  dirty: boolean;
  onApply: (next: RoleValues[]) => void;
}) {
  const { t } = useI18n();
  const llmRoles = roles.filter((r) => r.kind === "llm");
  const [model, setModel] = useState("");
  const [skipped, setSkipped] = useState<string[]>([]);
  const chosen = llmRoles.filter((r) => !skipped.includes(r.id));
  const ready = model !== "" && chosen.length > 0 && !busy && !dirty;

  return (
    <section
      aria-label={t("bulkModel")}
      className="mb-4 rounded-xl border border-line-soft bg-surface p-4"
    >
      <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold">
        <Layers size={15} className="text-accent" />
        {t("bulkModel")}
      </h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs font-medium text-muted">
          {t("newModel")}
          <select
            value={model}
            onChange={(e) => setModel(e.target.value)}
            className="rounded-lg border border-line-soft bg-surface-2 px-2 py-1.5 font-mono text-xs text-fg"
          >
            <option value="">{t("chooseModel")}</option>
            {byProvider(models, providers).map(([provider, names]) => (
              <optgroup
                key={provider}
                label={PROVIDER_NAMES[provider] ?? provider}
              >
                {names.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <button
          type="button"
          disabled={!ready}
          onClick={() => {
            const ids = new Set(chosen.map((r) => r.id));
            onApply(roles.map((r) => (ids.has(r.id) ? { ...r, model } : r)));
          }}
          className="rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-accent-fg hover:bg-accent-strong disabled:opacity-40"
        >
          {t("applyAndSave")}
        </button>
        {dirty && (
          <span className="pb-1.5 text-xs text-warn">
            {t("bulkWaitsForEdits")}
          </span>
        )}
      </div>
      <fieldset className="mt-3">
        <legend className="mb-1 text-xs font-medium text-muted">
          {t("bulkRoles")}
        </legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {llmRoles.map((role) => (
            <label key={role.id} className="flex items-center gap-1.5 text-xs">
              <input
                type="checkbox"
                checked={!skipped.includes(role.id)}
                onChange={(e) =>
                  setSkipped((current) =>
                    e.target.checked
                      ? current.filter((id) => id !== role.id)
                      : [...current, role.id],
                  )
                }
              />
              {role.display_name}
            </label>
          ))}
        </div>
      </fieldset>
    </section>
  );
}
