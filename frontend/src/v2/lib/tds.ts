/** Tax (TDS) held back from a fixed deposit. The shared transaction forms use this. */
export const TDS_LABEL = "Tax held back (TDS) (₹)";
export const TDS_HELP = "Enter the amount above before this tax. Your bank received the rest.";

/** Whether a transaction can have tax (TDS) held back: only money taken out of a fixed deposit. */
export function takesTds(kind: string | null | undefined, eventType: string): boolean {
  return kind === "fixed_deposit" && eventType === "WITHDRAWAL";
}
