import { Check } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ConfigGroupOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import { FieldInput } from "./FieldInput";
import {
  choices,
  describe,
  fieldKind,
  type JsonSchema,
  properties,
  rangeOf,
  resolve,
  shapeOf,
} from "./fields";
import { LoosenDialog } from "./LoosenDialog";
import { AppliesBadges, appliesOn, type FormContext } from "./SchemaFields";
import { useSave } from "./useSave";

type Values = Record<string, unknown>;

/** The keys that decide how often anything wakes up, by group. They are views
 * over the same settings as the groups' own pages, not a second copy. */
export const FREQUENCY: { group: string; paths: string[] }[] = [
  {
    group: "scheduler",
    paths: [
      "enabled",
      "premarket_at",
      "open_at",
      "close_at",
      "move_check_from",
      "move_check_until",
      "move_threshold_pct",
      "quiet_check.enabled",
      "quiet_check.full_meeting_every_days",
      "daily_budget_usd",
      "monthly_budget_usd",
    ],
  },
  {
    group: "newswatch",
    paths: [
      "waker.threshold",
      "waker.max_per_day",
      "waker.cooldown_minutes",
      "waker.window_start",
      "waker.window_end",
      "waker.trading_days_only",
      "waker.briefing_threshold",
      "waker.meeting_kinds",
      "briefing.max_items",
      "triage.batch_size",
    ],
  },
  {
    group: "meeting",
    paths: ["reflection.enabled", "reflection.weekday", "reflection.at"],
  },
];

export function getAt(values: Values, path: string[]): unknown {
  let node: unknown = values;
  for (const key of path) {
    if (node === null || typeof node !== "object") return undefined;
    node = (node as Values)[key];
  }
  return node;
}

export function setAt(values: Values, path: string[], value: unknown): Values {
  const next = JSON.parse(JSON.stringify(values)) as Values;
  let node = next;
  for (const key of path.slice(0, -1)) {
    const child = node[key];
    node[key] =
      child !== null && typeof child === "object" && !Array.isArray(child)
        ? child
        : {};
    node = node[key] as Values;
  }
  const leaf = path[path.length - 1];
  if (leaf !== undefined) node[leaf] = value;
  return next;
}

/** The schema of a dotted path, following nested objects. */
export function schemaAt(root: JsonSchema, path: string[]): JsonSchema | null {
  let schema: JsonSchema = root;
  let raw: JsonSchema | undefined;
  for (const key of path) {
    raw = properties(schema)[key];
    if (raw === undefined) return null;
    const shape = shapeOf(root, raw);
    if (shape.kind === "object") schema = shape.schema;
    else if (key !== path[path.length - 1]) return null;
  }
  return raw ?? null;
}

function Section({
  group,
  paths,
  onSaved,
}: {
  group: ConfigGroupOut;
  paths: string[];
  onSaved: () => void;
}) {
  const { t, word } = useI18n();
  const original = JSON.stringify(group.values);
  const [draft, setDraft] = useState<Values>(
    () => JSON.parse(original) as Values,
  );
  useEffect(() => setDraft(JSON.parse(original) as Values), [original]);
  const changed = JSON.stringify(draft) !== original;
  const flow = useSave(onSaved);
  const root = group.json_schema as JsonSchema;
  const ctx = {
    applies: group.applies,
    keyApplies: group.key_applies,
  } as FormContext;
  const locked = group.locked.map((l) => l.path);
  return (
    <section
      className="mb-6 rounded-2xl border border-line-soft bg-surface/80 px-4 py-3 shadow-card sm:px-6"
      data-frequency={group.name}
    >
      <div className="flex items-center gap-3">
        <h3 className="text-base font-semibold text-fg">{word(group.name)}</h3>
        <span className="flex-1" />
        {flow.savedAt !== null && !changed && (
          <span className="flex items-center gap-1 text-xs text-up">
            <Check size={13} />
            {t("savedOk")}
          </span>
        )}
        <button
          type="button"
          disabled={!changed || flow.busy}
          onClick={() =>
            void flow.save((confirm) =>
              api.saveConfig(group.name, draft, confirm),
            )
          }
          className="min-h-11 rounded-xl bg-accent px-4 text-sm font-semibold text-accent-fg hover:bg-accent-strong disabled:opacity-40"
        >
          {t("saveGroup", { group: word(group.name) })}
        </button>
      </div>
      {paths.map((path) => {
        const parts = path.split(".");
        const raw = schemaAt(root, parts);
        if (raw === null) return null;
        const fieldSchema = resolve(root, raw);
        const field = parts[parts.length - 1] ?? path;
        const value = getAt(draft, parts);
        return (
          <FieldInput
            key={path}
            group={group.name}
            field={field}
            path={path}
            kind={fieldKind(field, fieldSchema)}
            choices={choices(fieldSchema)}
            range={rangeOf(fieldSchema)}
            description={describe(raw, fieldSchema)}
            value={value === undefined ? fieldSchema.default : value}
            onChange={
              locked.includes(path)
                ? undefined
                : (next) => setDraft((d) => setAt(d, parts, next))
            }
            badge={<AppliesBadges applies={appliesOn(ctx, path)} />}
            error={flow.errors.find((e) => e.field === path)?.message}
          />
        );
      })}
      {flow.errors
        .filter((e) => !paths.includes(e.field))
        .map((e) => (
          <p key={`${e.field}-${e.message}`} className="mt-1 text-xs text-down">
            {e.field ? `${e.field}: ${e.message}` : e.message}
          </p>
        ))}
      {flow.pending && (
        <LoosenDialog
          loosenings={flow.pending.loosenings}
          onConfirm={flow.confirm}
          onCancel={flow.cancel}
        />
      )}
    </section>
  );
}

/** How often meetings and wake-ups happen, gathered from three files. */
export function FrequencyOverview({
  groups,
  onSaved,
}: {
  groups: ConfigGroupOut[];
  onSaved: () => void;
}) {
  const { t } = useI18n();
  return (
    <div>
      <h2 className="text-lg font-semibold text-fg">{t("frequencyTitle")}</h2>
      <p className="mb-4 mt-1 text-xs text-muted">{t("frequencyHelp")}</p>
      {FREQUENCY.map(({ group, paths }) => {
        const found = groups.find((g) => g.name === group);
        return found ? (
          <Section key={group} group={found} paths={paths} onSaved={onSaved} />
        ) : null;
      })}
    </div>
  );
}
