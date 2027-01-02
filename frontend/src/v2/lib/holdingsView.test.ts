import { describe, expect, it } from "vitest";
import { bucketIn, holdingsParams, holdingsViewIn, viewFor } from "./holdingsView";

describe("the address of Holdings", () => {
  it("names the asset type and view, and is read back", () => {
    expect(holdingsParams("funds", "performance")).toEqual(["bucket=funds", "view=performance"]);
    expect(bucketIn("#holdings?bucket=funds&view=performance")).toBe("funds");
    expect(holdingsViewIn("#holdings?bucket=funds&view=performance")).toBe("performance");
    expect(holdingsParams("all", "positions")).toEqual([]);
  });

  it("reads the type of an old address of Summary, and none from other pages or made-up types", () => {
    expect(bucketIn("#overview?bucket=us_stocks")).toBe("us_stocks");
    expect(bucketIn("#overview")).toBe("all");
    // The upstream app's name for it, as in a link from an extension.
    expect(bucketIn("#holdings?bucket=mutual_funds")).toBe("funds");
    expect(bucketIn("#attention?bucket=us_stocks")).toBe("all");
    expect(bucketIn("#holdings?bucket=nonsense")).toBe("all");
  });

  it("opens a type without the chosen view on its holdings, also in the address", () => {
    expect(viewFor("us_stocks", "dividends")).toBe("dividends");
    expect(viewFor("funds", "dividends")).toBe("positions");
    expect(viewFor("cash", "performance")).toBe("positions");
    expect(viewFor("all", "performance")).toBe("positions");
    expect(viewFor("nps", "lots")).toBe("lots");
    expect(viewFor("all", "closed")).toBe("closed");
    expect(viewFor("cash", "closed")).toBe("positions");
    expect(viewFor("cash", "jar")).toBe("jar");
    expect(viewFor("all", "jar")).toBe("positions");
    expect(viewFor("funds", "rebalance")).toBe("rebalance");
    expect(viewFor("india_stocks", "rebalance")).toBe("positions");
    expect(holdingsParams("funds", "fees")).toEqual(["bucket=funds"]);
  });
});
