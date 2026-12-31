/**
 * How a config value is edited and shown. Fractions such as 0.05 are shown as
 * 5 (%) and sent back as the string "0.05"; the decimal point is moved as text,
 * never through floats.
 */

export type FieldKind =
  | "select"
  | "choice-list"
  | "percent"
  | "decimal"
  | "number"
  | "integer"
  | "boolean"
  | "time"
  | "text"
  | "string-list";

export type JsonSchema = Record<string, unknown>;

/** Types a schema allows, without null; `anyOf` is flattened. */
function schemaTypes(schema: JsonSchema): string[] {
  const options = Array.isArray(schema.anyOf)
    ? (schema.anyOf as JsonSchema[])
    : [schema];
  return options
    .map((option) => option.type)
    .filter(
      (type): type is string => typeof type === "string" && type !== "null",
    );
}

function hasFormat(schema: JsonSchema, format: string): boolean {
  const options = Array.isArray(schema.anyOf)
    ? (schema.anyOf as JsonSchema[])
    : [schema];
  return options.some((option) => option.format === format);
}

/** The allowed words of an enum field (a Literal), or of a list of them. */
export function choices(schema: JsonSchema): string[] | undefined {
  const options = Array.isArray(schema.anyOf)
    ? (schema.anyOf as JsonSchema[])
    : [schema];
  for (const option of options) {
    const own = option.enum;
    if (Array.isArray(own)) return own.map(String);
    const items = option.items as JsonSchema | undefined;
    if (items && Array.isArray(items.enum)) return items.enum.map(String);
  }
  return undefined;
}

export function fieldKind(name: string, schema: JsonSchema): FieldKind {
  if (name.endsWith("_pct")) return "percent";
  if (hasFormat(schema, "time")) return "time";
  const types = schemaTypes(schema);
  const words = choices(schema);
  if (words !== undefined) {
    return types.includes("array") ? "choice-list" : "select";
  }
  if (types.includes("boolean")) return "boolean";
  if (types.includes("array")) return "string-list";
  if (types.includes("number") && types.includes("string")) return "decimal";
  if (types.includes("integer")) return "integer";
  if (types.includes("number")) return "number";
  return "text";
}

const NUMBER = /^-?(\d+)(?:\.(\d+))?$/;

/** Move the decimal point of a plain decimal string; null when not a number. */
export function movePoint(text: string, places: number): string | null {
  const match = NUMBER.exec(text.trim());
  if (match === null) return null;
  const negative = text.trim().startsWith("-");
  let whole = match[1] ?? "0";
  let fraction = match[2] ?? "";
  if (places > 0) {
    fraction = fraction.padEnd(places, "0");
    whole += fraction.slice(0, places);
    fraction = fraction.slice(places);
  } else {
    const shift = -places;
    whole = whole.padStart(shift + 1, "0");
    fraction = whole.slice(whole.length - shift) + fraction;
    whole = whole.slice(0, whole.length - shift);
  }
  whole = whole.replace(/^0+(?=\d)/, "");
  fraction = fraction.replace(/0+$/, "");
  const body = fraction ? `${whole}.${fraction}` : whole;
  return negative && body !== "0" ? `-${body}` : body;
}

export function toDisplay(kind: FieldKind, value: unknown): string {
  if (value === null || value === undefined) return "";
  if (kind === "percent") return movePoint(String(value), 2) ?? String(value);
  if (kind === "string-list" && Array.isArray(value)) return value.join(", ");
  return String(value);
}

export function fromDisplay(kind: FieldKind, text: string): unknown {
  const trimmed = text.trim();
  switch (kind) {
    case "percent":
      return movePoint(trimmed, -2) ?? trimmed;
    case "integer":
      return trimmed === ""
        ? null
        : Number.isInteger(Number(trimmed))
          ? Number(trimmed)
          : trimmed;
    case "number":
      return trimmed === ""
        ? null
        : Number.isFinite(Number(trimmed))
          ? Number(trimmed)
          : trimmed;
    case "boolean":
      return trimmed === "true";
    case "string-list":
      return trimmed
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean);
    default:
      return trimmed;
  }
}

/** Follow a local "#/$defs/Name" reference against the group's root schema. */
export function resolve(root: JsonSchema, schema: JsonSchema): JsonSchema {
  const ref = schema.$ref;
  if (typeof ref !== "string" || !ref.startsWith("#/$defs/")) return schema;
  const defs = (root.$defs ?? {}) as Record<string, JsonSchema>;
  return defs[ref.slice("#/$defs/".length)] ?? schema;
}

export function properties(schema: JsonSchema): Record<string, JsonSchema> {
  return (schema.properties ?? {}) as Record<string, JsonSchema>;
}

/** What a property holds: a group of fields, a name-to-value map, a list of
 * groups, or a single value. */
export type Shape =
  | { kind: "object"; schema: JsonSchema; optional: boolean }
  | { kind: "map"; value: JsonSchema; keyPattern?: string }
  | { kind: "object-list" }
  | { kind: "scalar"; schema: JsonSchema };

function nonNull(schema: JsonSchema): JsonSchema[] {
  return Array.isArray(schema.anyOf)
    ? (schema.anyOf as JsonSchema[]).filter((o) => o.type !== "null")
    : [schema];
}

export function shapeOf(root: JsonSchema, raw: JsonSchema): Shape {
  const options = nonNull(raw);
  const optional =
    Array.isArray(raw.anyOf) && options.length < raw.anyOf.length;
  const first = resolve(root, options[0] ?? raw);
  if (first.properties) return { kind: "object", schema: first, optional };
  const patterns = first.patternProperties as
    | Record<string, JsonSchema>
    | undefined;
  const extra = first.additionalProperties;
  if (patterns !== undefined) {
    const [keyPattern, value] = Object.entries(patterns)[0] ?? [];
    if (value) {
      return { kind: "map", value: resolve(root, value), keyPattern };
    }
  }
  if (extra !== undefined && typeof extra === "object" && extra !== null) {
    return { kind: "map", value: resolve(root, extra as JsonSchema) };
  }
  if (first.type === "array") {
    const items = first.items as JsonSchema | undefined;
    if (items !== undefined && resolve(root, items).properties) {
      return { kind: "object-list" };
    }
  }
  return { kind: "scalar", schema: raw };
}

/** "Range: 1 to 100" for a field the schema bounds, else undefined. */
export function rangeOf(
  schema: JsonSchema,
): { min?: string; max?: string } | undefined {
  const options = Array.isArray(schema.anyOf)
    ? (schema.anyOf as JsonSchema[])
    : [schema];
  const merged: JsonSchema = Object.assign({}, schema, ...options);
  const min =
    merged.minimum ?? merged.exclusiveMinimum ?? merged.ge ?? merged.gt;
  const max =
    merged.maximum ?? merged.exclusiveMaximum ?? merged.le ?? merged.lt;
  if (min === undefined && max === undefined) return undefined;
  return {
    min: min === undefined ? undefined : String(min),
    max: max === undefined ? undefined : String(max),
  };
}

/** The description of a property: its own, else its model's. */
export function describe(
  raw: JsonSchema,
  resolved: JsonSchema,
): string | undefined {
  const own = raw.description ?? resolved.description;
  return typeof own === "string" ? own : undefined;
}
