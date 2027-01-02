import { expect, type Page } from "@playwright/test";

/**
 * Turns privacy mode on and expects no rupee or dollar amount in the page's text, tooltips or labels.
 * `lawful` is a figure of the tax law, which is nobody's own and stays in view.
 */
export async function expectPrivacyHidesAmounts(page: Page, lawful?: RegExp): Promise<void> {
  await page.getByRole("button", { name: "Privacy" }).click();
  await expect(page.getByRole("button", { name: "Masked" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByLabel("amount hidden").filter({ visible: true }).first()).toBeVisible();
  const said = await page.evaluate(() => [
    document.body.textContent ?? "",
    ...Array.from(document.querySelectorAll("[title], [aria-label], [alt]")).flatMap((el) =>
      ["title", "aria-label", "alt"].map((name) => el.getAttribute(name) ?? "")
    ),
  ]);
  // The exchange rate is public and stays in view: "$1 = ₹92.48 · SBI".
  const shown = said
    .map((text) => text.replace(/\$1 = ₹\d+\.\d{2} · /g, ""))
    .map((text) => (lawful ? text.replace(lawful, "") : text))
    .flatMap((text) => text.match(/.{0,40}[₹$]\s*[\d,].{0,20}/g) ?? []);
  expect(shown).toEqual([]);
  await page.getByRole("button", { name: "Masked" }).click();
}
