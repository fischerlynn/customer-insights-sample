import type { Tier } from "../api/types";

export interface TierInfo {
  label: string;
  meaning: string;
}

export const TIERS: Record<Tier, TierInfo> = {
  computed: { label: "Computed", meaning: "Arithmetic, set logic or SQL. No model involved." },
  learned: {
    label: "Learned",
    meaning: "A small fitted model, used only because it beat a simple rule on held-out history.",
  },
  decision: { label: "Decision", meaning: "A typed yes/no from a decision model, checking a sentence against its evidence." },
  generated: { label: "Generated", meaning: "Free text from a language model, shown only after it passed validation." },
};

export const TIER_ORDER: readonly Tier[] = ["computed", "learned", "decision", "generated"];

export function isTier(value: string): value is Tier {
  return (TIER_ORDER as readonly string[]).includes(value);
}
