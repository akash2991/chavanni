/** The few parts of Markdown our own lists use: headings, tables, lists with tick boxes, paragraphs. */
export type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "text"; text: string }
  | { kind: "list"; items: { text: string; done: boolean | null; nested: boolean }[] }
  | { kind: "table"; head: string[]; rows: { cells: string[]; done: boolean | null }[] };

const TICK = /^\[([ x])\]\s*/;

const doneIn = (text: string) => {
  const tick = TICK.exec(text);
  return tick ? tick[1] === "x" : null;
};
const cellsOf = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

export function readMarkdown(source: string): Block[] {
  const blocks: Block[] = [];
  const lines = source.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const last = blocks[blocks.length - 1];
    const heading = /^(#{1,4}) (.+)$/.exec(line);
    const item = /^(\s*)- (.+)$/.exec(line);
    if (heading) blocks.push({ kind: "heading", level: heading[1].length, text: heading[2] });
    else if (item) {
      const one = { text: item[2].replace(TICK, ""), done: doneIn(item[2]), nested: item[1] !== "" };
      if (last?.kind === "list" && lines[i - 1].trim() !== "") last.items.push(one);
      else blocks.push({ kind: "list", items: [one] });
    } else if (line.startsWith("|") && /^\|[\s|:-]+\|$/.test(lines[i + 1] ?? "")) {
      const table: Block = { kind: "table", head: cellsOf(line), rows: [] };
      for (i += 2; lines[i]?.startsWith("|"); i++) {
        const cells = cellsOf(lines[i]);
        table.rows.push({ cells, done: doneIn(`${cells[0]} `) });
      }
      i -= 1;
      blocks.push(table);
    } else if (line.trim()) blocks.push({ kind: "text", text: line.trim() });
  }
  return blocks;
}
