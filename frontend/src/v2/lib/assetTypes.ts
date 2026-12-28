/** Custom assets with an asset filter of their own. The server keeps the same ids. */
export const ASSET_TYPES = [
  { id: "property", label: "Property", example: "e.g. Plot in Pune", note: "" },
  {
    id: "esop",
    label: "ESOP",
    example: "e.g. Example Ltd ESOP",
    note: "Add only options that have vested, at what they are worth after the exercise price. Tax on ESOPs isn't worked out here.",
  },
  {
    id: "pms",
    label: "PMS",
    example: "e.g. Example PMS",
    note: "Add each payment to the manager as a buy of 1 unit, then a valuation of all the units whenever you get a new value.",
  },
  {
    id: "cash",
    label: "Cash in hand",
    example: "e.g. Cash in hand",
    note: "It counts in net worth only. A buy adds to the cash there is, and a valuation says how much there is in all. The Cash filter on Summary has a shorter form.",
  },
] as const;
export type AssetType = (typeof ASSET_TYPES)[number]["id"];

/** The server's label of the investment type that Bank shows, and Holdings doesn't. */
export const BANK_ACCOUNTS = "Bank accounts";
/** The server's label of dollar cash at US brokers. */
export const US_WALLET = "US wallet";
/** The server's label of rupees kept outside a bank. */
export const CASH_IN_HAND = "Cash in hand";

export const PMS_CONTENTS = "What's inside isn't known until its statement is added.";

export const assetType = (id: string) => ASSET_TYPES.find((t) => t.id === id);

/** What the form suggests as a name. A plot has a type of its own here, so a custom asset is something else. */
export const exampleName = (kind: string) =>
  kind === "custom" ? "e.g. Gold coins or a painting" : assetType(kind)?.example;

/** The form's asset kinds are the server's, and the types a custom asset can have. */
export function kindAndType(choice: string): { kind: string; asset_type: "" | AssetType } {
  const type = assetType(choice);
  return type ? { kind: "custom", asset_type: type.id } : { kind: choice, asset_type: "" };
}
