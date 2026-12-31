import { Fragment, type ReactNode } from "react";

/**
 * The little markdown the roles write: paragraphs, line breaks, bullet and
 * numbered lists, headings, **bold** and `code`. Everything becomes React
 * text nodes, so no HTML in the text is ever interpreted.
 */

type Block =
  | { kind: "p"; lines: string[] }
  | { kind: "h"; text: string }
  | { kind: "ul" | "ol"; items: string[] };

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const HEADING = /^\s*#{1,6}\s+(.*)$/;

export function parseBlocks(source: string): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  const flush = () => {
    if (para.length > 0) blocks.push({ kind: "p", lines: para });
    para = [];
  };
  for (const raw of source.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.trimEnd();
    if (line.trim() === "") {
      flush();
      continue;
    }
    const bullet = BULLET.exec(line);
    const numbered = bullet ? null : NUMBERED.exec(line);
    const heading = HEADING.exec(line);
    if (bullet || numbered) {
      flush();
      const kind = bullet ? "ul" : "ol";
      const item = (bullet ?? numbered)?.[1] ?? "";
      const prev = blocks[blocks.length - 1];
      if (prev && prev.kind === kind) prev.items.push(item);
      else blocks.push({ kind, items: [item] });
    } else if (heading) {
      flush();
      blocks.push({ kind: "h", text: heading[1] ?? "" });
    } else {
      para.push(line.trim());
    }
  }
  flush();
  return blocks;
}

/** Keys from the items themselves, numbered when one repeats. */
function keyed<T>(items: T[], text: (item: T) => string): [string, T][] {
  const seen = new Map<string, number>();
  return items.map((item) => {
    const base = text(item);
    const n = seen.get(base) ?? 0;
    seen.set(base, n + 1);
    return [`${base}#${n}`, item];
  });
}

const INLINE = /(\*\*[^*\n]+?\*\*|__[^_\n]+?__|`[^`\n]+`)/g;

export function inline(text: string): ReactNode[] {
  return text.split(INLINE).map((part, i) => {
    const key = `${i}-${part.length}`;
    if (
      (part.startsWith("**") && part.endsWith("**") && part.length > 4) ||
      (part.startsWith("__") && part.endsWith("__") && part.length > 4)
    )
      return (
        <strong key={key} className="font-semibold text-fg">
          {part.slice(2, -2)}
        </strong>
      );
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2)
      return (
        <code
          key={key}
          className="rounded-sm bg-accent/10 px-1 font-mono text-[0.92em] text-accent"
        >
          {part.slice(1, -1)}
        </code>
      );
    return <Fragment key={key}>{part}</Fragment>;
  });
}

export function Markdown({
  text,
  className = "",
}: {
  text: string;
  className?: string;
}) {
  const blocks = parseBlocks(text);
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      {blocks.map((b, i) => {
        const key = `${b.kind}-${i}`;
        if (b.kind === "h")
          return (
            <p key={key} className="font-semibold text-fg">
              {inline(b.text)}
            </p>
          );
        if (b.kind === "p")
          return (
            <p key={key}>
              {keyed(b.lines, (line) => line).map(([key, line], j) => (
                <Fragment key={key}>
                  {j > 0 && <br />}
                  {inline(line)}
                </Fragment>
              ))}
            </p>
          );
        const List = b.kind;
        return (
          <List
            key={key}
            className={`flex flex-col gap-0.5 pl-5 marker:text-subtle ${
              b.kind === "ul" ? "list-disc" : "list-decimal"
            }`}
          >
            {keyed(b.items, (item) => item).map(([key, item]) => (
              <li key={key}>{inline(item)}</li>
            ))}
          </List>
        );
      })}
    </div>
  );
}
