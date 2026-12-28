/** Custom assets with an asset filter of their own. The server keeps the same ids. */
export const ASSET_TYPES = [
  { id: "property", label: "Property" },
  { id: "esop", label: "ESOP" },
] as const;
export type AssetType = (typeof ASSET_TYPES)[number]["id"];

/** The form's asset kinds are the server's, and the types a custom asset can have. */
export function kindAndType(choice: string): { kind: string; asset_type: "" | AssetType } {
  const type = ASSET_TYPES.find((t) => t.id === choice);
  return type ? { kind: "custom", asset_type: type.id } : { kind: choice, asset_type: "" };
}
