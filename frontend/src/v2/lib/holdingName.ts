import type { components } from "../../api/schema";

type Named = Pick<components["schemas"]["HoldingDto"], "name" | "display_name">;

/** The name to show for a holding: an ETF's exchange symbol, or its full name for anything else. */
export function holdingName(holding: Named): string {
  return holding.display_name || holding.name;
}
