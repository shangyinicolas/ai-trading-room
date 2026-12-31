/** A soft coloured badge with the role's initials; clicking it @mentions the role. */

const COLOURS: [RegExp, string][] = [
  [/_analyst$/, "bg-info/15 text-info ring-info/30"],
  [/^bull_/, "bg-up/15 text-up ring-up/30"],
  [/^bear_/, "bg-down/15 text-down ring-down/30"],
  [/_risk$/, "bg-warn/15 text-warn ring-warn/30"],
  [
    /^(research_manager|trader|portfolio_manager)$/,
    "bg-violet/15 text-violet ring-violet/30",
  ],
  [/^manager$/, "bg-accent/15 text-accent ring-accent/30"],
  [/^execution$/, "bg-surface-3 text-muted ring-line"],
];

export function avatarColour(roleId: string): string {
  return (
    COLOURS.find(([pattern]) => pattern.test(roleId))?.[1] ??
    "bg-surface-3 text-muted ring-line"
  );
}

export function initials(name: string): string {
  const words = name.split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    return `${words[0]?.[0] ?? ""}${words[1]?.[0] ?? ""}`.toUpperCase();
  }
  return (words[0] ?? "?").slice(0, 2).toUpperCase();
}

interface Props {
  roleId: string;
  /** Display name, for the initials. */
  name: string;
  /** The name shown in tooltips. */
  label?: string;
  onMention?: (roleId: string) => void;
  size?: "sm" | "md";
}

export function RoleAvatar({
  roleId,
  name,
  label = name,
  onMention,
  size = "md",
}: Props) {
  const box = size === "sm" ? "h-7 w-7 text-[10px]" : "h-9 w-9 text-xs";
  const look = `${box} ${avatarColour(roleId)} inline-flex shrink-0 items-center justify-center rounded-lg font-bold ring-1 ring-inset`;
  if (!onMention) {
    return (
      <span className={look} title={label}>
        {initials(name)}
      </span>
    );
  }
  return (
    <button
      type="button"
      aria-label={`@${name}`}
      title={`@${label}`}
      className={`${look} transition-transform hover:scale-105`}
      onClick={() => onMention(roleId)}
    >
      {initials(name)}
    </button>
  );
}
