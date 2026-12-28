import { expect, type Locator } from "@playwright/test";

/** In each column, the whole-number part of every figure ends at the same place, rows and total alike. */
export async function expectFiguresLineUp(table: Locator, headings: string[]): Promise<void> {
  await table.page().evaluate(() => document.fonts.ready);
  const columns = await table.evaluate((el, names) => {
    const heads = [...el.querySelectorAll("thead th")].map((th) => th.textContent ?? "");
    return names.map((name) => {
      const at = heads.findIndex((text) => text.startsWith(name));
      return [...el.querySelectorAll("tbody tr, tfoot tr")].flatMap((row) => {
        const texts = document.createTreeWalker(row.children[at], NodeFilter.SHOW_TEXT);
        for (let node = texts.nextNode(); node; node = texts.nextNode()) {
          const digits = /\d[\d,]*/.exec(node.textContent ?? "");
          if (!digits) continue;
          const end = digits.index + digits[0].length;
          const last = document.createRange();
          last.setStart(node, end - 1);
          last.setEnd(node, end);
          return [last.getBoundingClientRect().right];
        }
        return [];
      });
    });
  }, headings);
  columns.forEach((edges, i) => {
    expect(edges.length, headings[i]).toBeGreaterThan(1);
    expect(Math.max(...edges) - Math.min(...edges), headings[i]).toBeLessThan(1);
  });
}
