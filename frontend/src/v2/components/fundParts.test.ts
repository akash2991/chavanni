import { describe, expect, it } from "vitest";
import { fundHouse } from "./fundParts";

describe("fundHouse", () => {
  it.each([
    ["HDFC Mutual Fund", "HDFC"],
    ["quant Mutual Fund", "quant"],
    ["  Mirae  Asset   Mutual Fund ", "Mirae Asset"],
    ["Axis MF", "Axis"],
    ["Sample Asset Management Company Limited", "Sample"],
    ["Sample AMC Pvt. Ltd.", "Sample"],
    ["Bank of India Mutual Fund", "Bank of India"],
  ])("shortens %s to %s", (amc, label) => expect(fundHouse(amc)?.label).toBe(label));

  it("knows one house by its different spellings", () => {
    const id = fundHouse("ICICI Prudential Mutual Fund")?.id;
    for (const amc of ["ICICI PRUDENTIAL MF", "Icici-Prudential AMC", "ICICI Prudential"]) expect(fundHouse(amc)?.id).toBe(id);
    expect(fundHouse("Parag Parikh Mutual Fund")?.id).toBe(fundHouse("PPFAS Mutual Fund")?.id);
    expect(fundHouse("HDFC Mutual Fund")?.id).not.toBe(id);
  });

  it.each([null, undefined, "", " ", "Mutual Fund", "Mutual Fund (111Q)", "UNKNOWN"])("names no house for %j", (amc) =>
    expect(fundHouse(amc)).toBeNull()
  );
});
