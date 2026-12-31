import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import type { ConfigOptionsOut, FieldError } from "../api/types.gen";
import { type Key, useI18n } from "../i18n";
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
import { type Stage, StagesEditor } from "./StagesEditor";

type Values = Record<string, unknown>;

export interface Lock {
  path: string;
  reason: string;
  text: string;
}

export interface FormContext {
  group: string;
  root: JsonSchema;
  errors: FieldError[];
  options: ConfigOptionsOut;
  locked: Lock[];
  /** Group-wide ways a change takes effect. */
  applies: string[];
  keyApplies: Record<string, string>;
  /** Paths of the schema (with `*`) to highlight, from the search box. */
  highlight: string[];
  /** Missing when the group is read-only. */
  onChange?: (path: string[], value: unknown) => void;
}

const BADGE: Record<string, Key> = {
  immediate: "badgeImmediate",
  next_meeting: "badgeNextMeeting",
  next_tick: "badgeNextTick",
  restart_backend: "badgeRestartBackend",
  restart_broker: "badgeRestartBroker",
  restart_guard: "badgeRestartGuard",
};

const LOCK_TEXT: Record<string, Key> = {
  secret: "lockSecret",
  real_money: "lockRealMoney",
  process_wiring: "lockProcessWiring",
  data_location: "lockDataLocation",
  network_exposure: "lockNetworkExposure",
  fetch_target: "lockFetchTarget",
  safety_switch: "lockSafetySwitch",
};

/** A map whose keys are fixed by the code: its entries cannot be added or removed. */
const FIXED_MAPS = new Set(["meeting.meetings"]);

function match(pattern: string, path: string): boolean {
  const a = pattern.split(".");
  const b = path.split(".");
  return (
    a.length <= b.length && a.every((part, i) => part === "*" || part === b[i])
  );
}

/** A lock on this path or on a group that contains it. */
function lockOn(ctx: FormContext, path: string): Lock | undefined {
  return ctx.locked.find((lock) => match(lock.path, path));
}

export function appliesOn(ctx: FormContext, path: string): string[] {
  const parts = path.split(".");
  for (let n = parts.length; n > 0; n--) {
    const hit = ctx.keyApplies[parts.slice(0, n).join(".")];
    if (hit !== undefined) return [hit];
  }
  return ctx.applies;
}

export function AppliesBadges({ applies }: { applies: string[] }) {
  const { t } = useI18n();
  return (
    <>
      {applies.map((a) =>
        BADGE[a] === undefined ? null : (
          <span
            key={a}
            data-applies={a}
            className={`rounded-full px-1.5 py-px text-[11px] ${
              a === "immediate"
                ? "bg-up/15 text-up"
                : a.startsWith("restart")
                  ? "bg-warn/15 text-warn"
                  : "bg-info/15 text-info"
            }`}
          >
            {t(BADGE[a])}
          </span>
        ),
      )}
    </>
  );
}

function errorFor(errors: FieldError[], path: string): string | undefined {
  return errors.find((e) => e.field === path)?.message;
}

/** A value for a new map entry: each field's default, "0" or "" when it has none. */
export function blankFrom(root: JsonSchema, schema: JsonSchema): unknown {
  const props = properties(schema);
  if (Object.keys(props).length === 0) return "";
  const out: Values = {};
  const required = new Set((schema.required ?? []) as string[]);
  for (const [name, raw] of Object.entries(props)) {
    if (!required.has(name)) continue;
    const field = resolve(root, raw);
    const kind = fieldKind(name, field);
    out[name] =
      field.default !== undefined
        ? field.default
        : kind === "decimal" || kind === "percent"
          ? "0"
          : kind === "integer" || kind === "number"
            ? 0
            : kind === "boolean"
              ? false
              : kind === "string-list" || kind === "choice-list"
                ? []
                : "";
  }
  return out;
}

function Heading({ field }: { field: string }) {
  const { word } = useI18n();
  return <h3 className="mb-1 text-sm font-semibold text-fg">{word(field)}</h3>;
}

function MapEditor({
  ctx,
  field,
  path,
  real,
  entries,
  value,
  valueSchema,
  raw,
}: {
  ctx: FormContext;
  field: string;
  path: string;
  real: string;
  entries: Values;
  value: JsonSchema;
  valueSchema: JsonSchema;
  raw: JsonSchema;
}) {
  const { t } = useI18n();
  const [name, setName] = useState("");
  const fixed = FIXED_MAPS.has(`${ctx.group}.${path}`);
  const lockedBy = lockOn(ctx, real);
  const locked = lockedBy !== undefined;
  const set = ctx.onChange;
  const editable = set !== undefined && !locked;
  const isObject = Object.keys(properties(value)).length > 0;
  const add = () => {
    const key = name.trim();
    if (key === "" || key in entries || !set) return;
    set(real.split("."), { ...entries, [key]: blankFrom(ctx.root, value) });
    setName("");
  };
  const remove = (key: string) => {
    if (!set) return;
    const next = { ...entries };
    delete next[key];
    set(real.split("."), next);
  };
  return (
    <section className="mb-6" data-map={`${ctx.group}.${path}`}>
      <div className="flex flex-wrap items-center gap-2">
        <Heading field={field} />
        <AppliesBadges applies={appliesOn(ctx, real)} />
      </div>
      <div>
        {Object.entries(entries).map(([key, item]) => (
          <div key={key} className="border-l-2 border-line-soft pl-3">
            {isObject ? (
              <>
                <div className="mt-2 flex items-center gap-2">
                  <span className="font-mono text-xs font-semibold text-fg">
                    {key}
                  </span>
                  {editable && !fixed && (
                    <button
                      type="button"
                      aria-label={`${t("removeEntry")} ${key}`}
                      onClick={() => remove(key)}
                      className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-surface-3 hover:text-down"
                    >
                      <Trash2 size={13} />
                    </button>
                  )}
                </div>
                <ObjectFields
                  ctx={ctx}
                  schema={value}
                  values={(item ?? {}) as Values}
                  schemaPrefix={`${path}.*.`}
                  realPrefix={`${real}.${key}.`}
                />
              </>
            ) : (
              <div className="flex items-center gap-2">
                <div className="min-w-0 flex-1">
                  <FieldInput
                    group={ctx.group}
                    field={field}
                    path={`${path}.*`}
                    title={key}
                    kind={fieldKind(key, value)}
                    choices={choices(value)}
                    description={describe(raw, valueSchema)}
                    value={item}
                    locked={lockedBy ? lockText(t, lockedBy) : undefined}
                    onChange={
                      editable
                        ? (next) => set?.([...real.split("."), key], next)
                        : undefined
                    }
                    error={errorFor(ctx.errors, `${real}.${key}`)}
                  />
                </div>
                {editable && !fixed && (
                  <button
                    type="button"
                    aria-label={`${t("removeEntry")} ${key}`}
                    onClick={() => remove(key)}
                    className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-surface-3 hover:text-down"
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
      {editable && !fixed && (
        <div className="mt-3 flex items-center gap-2">
          <input
            aria-label={t("entryName")}
            placeholder={t("entryName")}
            value={name}
            onChange={(event) => setName(event.target.value)}
            className="min-h-11 w-40 rounded-lg border border-line bg-surface-2 px-3 text-sm text-fg"
          />
          <button
            type="button"
            onClick={add}
            className="flex min-h-11 items-center gap-1 rounded-lg border border-line px-3 text-sm text-muted hover:bg-surface-2 hover:text-fg"
          >
            <Plus size={13} />
            {t("addEntry")}
          </button>
        </div>
      )}
      {errorFor(ctx.errors, real) && (
        <p className="mt-1 text-xs text-down">{errorFor(ctx.errors, real)}</p>
      )}
    </section>
  );
}

/** The fields of one object schema; nested groups, maps and lists recurse. */
export function ObjectFields({
  ctx,
  schema,
  values,
  schemaPrefix,
  realPrefix,
}: {
  ctx: FormContext;
  schema: JsonSchema;
  values: Values;
  schemaPrefix: string;
  realPrefix: string;
}) {
  const { t } = useI18n();
  return (
    <>
      {Object.entries(properties(schema)).map(([field, raw]) => {
        const path = `${schemaPrefix}${field}`;
        const real = `${realPrefix}${field}`;
        const value = values[field];
        const shape = shapeOf(ctx.root, raw);
        const fieldSchema = resolve(ctx.root, raw);
        const lock = lockOn(ctx, real);
        const set = ctx.onChange;
        const editable = set !== undefined && lock === undefined;
        if (field === "stages" && set) {
          return (
            <div key={field} className="border-b border-line-soft pt-3">
              <Heading field={field} />
              <StagesEditor
                stages={(value ?? []) as Stage[]}
                kinds={ctx.options.stage_kinds}
                roleIds={ctx.options.role_ids}
                onChange={(stages) => set(real.split("."), stages)}
              />
              {errorFor(ctx.errors, real) && (
                <p className="text-xs text-down">
                  {errorFor(ctx.errors, real)}
                </p>
              )}
            </div>
          );
        }
        if (shape.kind === "object") {
          const current = value as Values | null | undefined;
          if (current === null || current === undefined) {
            return (
              <section key={field} className="mb-6">
                <Heading field={field} />
                <p className="text-xs text-muted">{t("notSetValue")}</p>
                {editable && (
                  <button
                    type="button"
                    onClick={() => set?.(real.split("."), {})}
                    className="mt-1 flex min-h-11 items-center gap-1 rounded-lg border border-line px-3 text-sm text-muted hover:bg-surface-2"
                  >
                    <Plus size={12} />
                    {t("addEntry")}
                  </button>
                )}
              </section>
            );
          }
          return (
            <section key={field} className="mb-6" data-block={path}>
              <Heading field={field} />
              <ObjectFields
                ctx={ctx}
                schema={shape.schema}
                values={current}
                schemaPrefix={`${path}.`}
                realPrefix={`${real}.`}
              />
            </section>
          );
        }
        if (shape.kind === "map") {
          return (
            <MapEditor
              key={field}
              ctx={ctx}
              field={field}
              path={path}
              real={real}
              entries={(value ?? {}) as Values}
              value={shape.value}
              valueSchema={fieldSchema}
              raw={raw}
            />
          );
        }
        if (shape.kind === "object-list") {
          return (
            <div key={field} className="border-b border-line-soft py-3 text-xs">
              <div className="mb-1 font-mono text-muted">{field}</div>
              <pre className="whitespace-pre-wrap text-fg">
                {JSON.stringify(value, null, 2)}
              </pre>
            </div>
          );
        }
        const kind = fieldKind(field, shape.schema);
        return (
          <FieldInput
            key={field}
            group={ctx.group}
            field={field}
            path={path}
            kind={kind}
            choices={choices(shape.schema)}
            range={rangeOf(shape.schema)}
            description={describe(raw, fieldSchema)}
            value={value === undefined ? fieldSchema.default : value}
            onChange={
              editable ? (next) => set?.(real.split("."), next) : undefined
            }
            locked={lock ? lockText(t, lock) : undefined}
            badge={<AppliesBadges applies={appliesOn(ctx, real)} />}
            highlight={ctx.highlight.includes(path)}
            error={errorFor(ctx.errors, real)}
          />
        );
      })}
    </>
  );
}

function lockText(
  t: (key: Key, vars?: Record<string, unknown>) => string,
  lock: Lock,
): string {
  const key = LOCK_TEXT[lock.reason];
  return `${t("lockedFileOnly")}: ${key ? t(key) : lock.text} ${t("lockedNote")}`;
}
