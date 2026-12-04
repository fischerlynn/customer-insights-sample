import { useCallback, useMemo, useState } from "react";
import type { Evidence } from "../api/types";

export const evidenceAnchor = (id: string): string => `evidence-${id}`;

export interface EvidenceIndex {
  /** 1-based citation numbers in the order the evidence is listed. */
  numbers: ReadonlyMap<string, number>;
  labels: ReadonlyMap<string, string>;
}

export function useEvidenceIndex(evidence: readonly Evidence[]): EvidenceIndex {
  return useMemo(
    () => ({
      numbers: new Map(evidence.map((record, index) => [record.id, index + 1])),
      labels: new Map(evidence.map((record) => [record.id, record.label])),
    }),
    [evidence],
  );
}

/** Tracks the highlighted evidence record and moves the reader to it. */
export function useEvidenceFocus() {
  const [activeId, setActiveId] = useState<string | null>(null);
  const activate = useCallback((id: string) => {
    setActiveId(id);
    const target = document.getElementById(evidenceAnchor(id));
    if (!target) return;
    // Smoothness comes from the stylesheet's scroll-behavior, which honours prefers-reduced-motion.
    target.scrollIntoView({ block: "center" });
    target.focus({ preventScroll: true });
  }, []);
  return { activeId, activate };
}
