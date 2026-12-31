import { describe, expect, it } from "vitest";
import {
  choices,
  fieldKind,
  fromDisplay,
  rangeOf,
  shapeOf,
  toDisplay,
} from "./fields";

describe("percent fields", () => {
  it("shows fractions as percents without float maths", () => {
    expect(toDisplay("percent", "0.05")).toBe("5");
    expect(toDisplay("percent", "0.005")).toBe("0.5");
    expect(toDisplay("percent", "0.2")).toBe("20");
    expect(toDisplay("percent", "0.10")).toBe("10");
    expect(toDisplay("percent", "1")).toBe("100");
  });

  it("sends percents back as fraction strings", () => {
    expect(fromDisplay("percent", "20")).toBe("0.2");
    expect(fromDisplay("percent", "0.2")).toBe("0.002");
    expect(fromDisplay("percent", "5")).toBe("0.05");
    expect(fromDisplay("percent", "100")).toBe("1");
    expect(fromDisplay("percent", " 12.5 ")).toBe("0.125");
  });

  it("keeps text that is not a number for the server to reject", () => {
    expect(fromDisplay("percent", "abc")).toBe("abc");
  });
});

describe("field kinds", () => {
  it("reads the kind from the name and the schema", () => {
    expect(fieldKind("stock_max_weight_pct", {})).toBe("percent");
    expect(fieldKind("open_at", { type: "string", format: "time" })).toBe(
      "time",
    );
    expect(fieldKind("enabled", { type: "boolean" })).toBe("boolean");
    expect(fieldKind("max_positions", { type: "integer" })).toBe("integer");
    expect(fieldKind("tick_s", { type: "number" })).toBe("number");
    expect(
      fieldKind("stop_atr", {
        anyOf: [{ type: "number" }, { type: "string" }],
      }),
    ).toBe("decimal");
    expect(
      fieldKind("countdown_s", {
        anyOf: [{ type: "integer" }, { type: "null" }],
      }),
    ).toBe("integer");
    expect(
      fieldKind("skills", { type: "array", items: { type: "string" } }),
    ).toBe("string-list");
  });

  it("converts integers and lists for the server", () => {
    expect(fromDisplay("integer", "4")).toBe(4);
    expect(fromDisplay("integer", "")).toBe(null);
    expect(fromDisplay("boolean", "true")).toBe(true);
    expect(fromDisplay("string-list", "a, b ,c")).toEqual(["a", "b", "c"]);
    expect(toDisplay("string-list", ["a", "b"])).toBe("a, b");
    expect(toDisplay("integer", null)).toBe("");
  });
});

describe("schema shapes", () => {
  const root = {
    $defs: {
      Stock: { properties: { sector: { type: "string" } } },
      Block: { properties: { a: { type: "integer" } } },
    },
  };

  it("tells groups, maps, lists and single values apart", () => {
    expect(shapeOf(root, { $ref: "#/$defs/Block" }).kind).toBe("object");
    expect(
      shapeOf(root, { anyOf: [{ $ref: "#/$defs/Block" }, { type: "null" }] }),
    ).toMatchObject({ kind: "object", optional: true });
    expect(
      shapeOf(root, {
        patternProperties: { "^[A-Z]+$": { $ref: "#/$defs/Stock" } },
      }),
    ).toMatchObject({ kind: "map", keyPattern: "^[A-Z]+$" });
    expect(
      shapeOf(root, { additionalProperties: { $ref: "#/$defs/Stock" } }).kind,
    ).toBe("map");
    expect(
      shapeOf(root, { type: "array", items: { $ref: "#/$defs/Block" } }).kind,
    ).toBe("object-list");
    expect(shapeOf(root, { type: "integer" }).kind).toBe("scalar");
  });

  it("reads enum words and bounds", () => {
    expect(choices({ enum: ["a", "b"] })).toEqual(["a", "b"]);
    expect(choices({ type: "array", items: { enum: ["x"] } })).toEqual(["x"]);
    expect(fieldKind("mode", { enum: ["a"] })).toBe("select");
    expect(fieldKind("modes", { type: "array", items: { enum: ["a"] } })).toBe(
      "choice-list",
    );
    expect(rangeOf({ type: "integer", minimum: 1, maximum: 9 })).toEqual({
      min: "1",
      max: "9",
    });
    expect(rangeOf({ type: "integer" })).toBeUndefined();
  });
});
