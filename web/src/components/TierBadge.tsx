import { isTier, TIERS } from "./tiers";

interface TierBadgeProps {
  /** A Tier; any other string (from a free-form API field) renders as an unrecognised tier. */
  tier: string;
  method?: string | undefined;
  detail?: string | null | undefined;
  /** Print the method next to the badge instead of only in the tooltip. */
  showMethod?: boolean;
}

/** Marks which tier produced a value: shape, colour and word all carry the tier. */
export function TierBadge({ tier, method, detail, showMethod = false }: TierBadgeProps) {
  const known = isTier(tier);
  const label = known ? TIERS[tier].label : tier;
  const description = [known ? TIERS[tier].meaning : "Unrecognised tier.", method, detail].filter(Boolean).join(" ");
  return (
    <span className="tier" data-tier={known ? tier : "unknown"} title={description}>
      <span className="tier__glyph" aria-hidden="true" />
      <span className="tier__label">{label}</span>
      {method && showMethod ? <span className="tier__method">{method}</span> : null}
      <span className="visually-hidden">{`: ${description}`}</span>
    </span>
  );
}
