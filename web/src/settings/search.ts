import type { ConfigGroupOut } from "../api/types.gen";
import {
  describe,
  type JsonSchema,
  properties,
  resolve,
  shapeOf,
} from "./fields";

export interface SettingEntry {
  group: string;
  /** Path in the schema, `*` for a name the user chose. */
  path: string;
  label: string;
  help: string;
}

function walk(
  group: string,
  root: JsonSchema,
  schema: JsonSchema,
  prefix: string,
  out: SettingEntry[],
): void {
  for (const [field, raw] of Object.entries(properties(schema))) {
    const path = `${prefix}${field}`;
    const shape = shapeOf(root, raw);
    if (shape.kind === "object") {
      walk(group, root, shape.schema, `${path}.`, out);
      continue;
    }
    if (shape.kind === "map" && Object.keys(properties(shape.value)).length) {
      walk(group, root, shape.value, `${path}.*.`, out);
      continue;
    }
    out.push({
      group,
      path,
      label: field.replaceAll("_", " "),
      help: describe(raw, resolve(root, raw)) ?? "",
    });
  }
}

/** Every setting of every group, flattened for the search box. */
export function indexSettings(groups: ConfigGroupOut[]): SettingEntry[] {
  const out: SettingEntry[] = [];
  for (const group of groups) {
    walk(
      group.name,
      group.json_schema as JsonSchema,
      group.json_schema as JsonSchema,
      "",
      out,
    );
  }
  return out;
}

/** Entries whose name, key, group or help contains every word of the query. */
export function searchSettings(
  entries: SettingEntry[],
  query: string,
): SettingEntry[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return [];
  return entries
    .filter((entry) => {
      const text =
        `${entry.label} ${entry.group}.${entry.path} ${entry.help}`.toLowerCase();
      return words.every((word) => text.includes(word));
    })
    .slice(0, 30);
}
