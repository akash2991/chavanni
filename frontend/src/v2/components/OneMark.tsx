import React from "react";
import type { components } from "../../api/schema";
import { InfoTip } from "../../components/common/InfoTip";
import { QualityBadge } from "../../components/common/QualityBadge";
import { hasQualityBadge, maskQualityText } from "../../lib/quality";

type Quality = components["schemas"]["QualityDto"];
export interface Note {
  label: string;
  note: string;
}

const asReason = ({ label, note }: Note) => ({
  code: "note", label, note, count: 0, value: null, value_unknown: false, link_path: null,
});

/**
 * The one mark of a card: what makes its figures uncertain, and `notes` on what they count, behind
 * a press, the keyboard or the pointer. Without a doubt it is only the question mark.
 */
export const OneMark: React.FC<{
  /** What the mark is for, in its accessible name. */
  subject: string;
  /** The card's figures, the main one first. `of` names the figure when a reason is only its own. */
  figures?: { of: string; quality: Quality | null | undefined }[];
  notes?: (Note | false | "" | null | undefined)[];
  privacy: boolean;
}> = ({ subject, figures = [], notes = [], privacy }) => {
  const extra = notes.filter((n): n is Note => Boolean(n));
  const first = figures.map((f) => f.quality).find(hasQualityBadge);
  if (first) {
    const whose = new Map<string, string[]>();
    const all = figures.flatMap(({ of, quality }) =>
      (quality?.reasons ?? []).filter((reason) => {
        const id = `${reason.code} ${reason.note}`;
        const seen = whose.get(id);
        whose.set(id, [...(seen ?? []), of]);
        return !seen;
      })
    );
    const reasons = all.map((reason) => {
      const of = whose.get(`${reason.code} ${reason.note}`)!;
      return of.length === figures.length ? reason : { ...reason, label: `${reason.label} (only ${of.join(", ")})` };
    });
    return (
      <QualityBadge quality={{ ...first, reasons: [...reasons, ...extra.map(asReason)] }} subject={subject} compact />
    );
  }
  if (extra.length === 0) return null;
  return (
    <InfoTip
      label={subject}
      ariaLabel={`Explain ${subject}`}
      explanation={extra.map((n) => `${n.label}: ${maskQualityText(n.note, privacy)}`).join("\n")}
    />
  );
};
