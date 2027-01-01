import React from "react";
import { Card } from "../../components/ui";
import type { Block } from "../lib/plainMarkdown";

const PIECE = /(\*\*.+?\*\*|`[^`]+`|\[[^\]]+\]\(https:\/\/[^\s)]+\)|https:\/\/[^\s<>"`]+)/;
const NAMED_LINK = /^\[([^\]]+)\]\((https:\/\/[^\s)]+)\)$/;

/** Only a web address that starts with https, so nothing in a file can run from a link. */
const safeAddress = (address: string) => {
  try {
    const url = new URL(address);
    return url.protocol === "https:" && url.hostname !== "";
  } catch {
    // Not an address: it stays as the text that was written.
    return false;
  }
};

const Link: React.FC<{ to: string; children: React.ReactNode }> = ({ to, children }) => (
  <a href={to} target="_blank" rel="noopener noreferrer" className="break-words text-accent underline underline-offset-2">
    {children}
    <span className="sr-only"> (opens in a new tab)</span>
  </a>
);

const piece = (part: string, key: number) => {
  if (part.startsWith("**")) return <strong key={key}><Words text={part.slice(2, -2)} /></strong>;
  if (part.startsWith("`")) return <code key={key} className="break-all">{part.slice(1, -1)}</code>;
  const named = NAMED_LINK.exec(part);
  if (named) return safeAddress(named[2]) ? <Link key={key} to={named[2]}>{named[1]}</Link> : part;
  if (part.startsWith("https://")) {
    // A full stop or bracket after an address belongs to the sentence.
    const address = part.replace(/[.,;:!?)\]]+$/, "");
    if (!safeAddress(address)) return part;
    return <React.Fragment key={key}><Link to={address}>{address}</Link>{part.slice(address.length)}</React.Fragment>;
  }
  return part;
};

/** Bold, code and https links. Everything else is plain text, so nothing in the file can run. */
export const Words: React.FC<{ text: string }> = ({ text }) => <>{text.split(PIECE).map(piece)}</>;

export const Tick: React.FC<{ done: boolean; says?: { done: string; open: string } }> = ({
  done, says = { done: "Added", open: "Still missing" },
}) => (
  <span className={done ? "text-gain" : "text-warning"}>
    <span aria-hidden>{done ? "☑" : "☐"}</span>
    <span className="sr-only">{done ? says.done : says.open}</span>
  </span>
);

/** One block of a file of ours. Without `showDone`, what is ticked is left out. */
export const Part: React.FC<{ block: Block; showDone?: boolean }> = ({ block, showDone = true }) => {
  if (block.kind === "heading") {
    return block.level > 3 ? (
      <h4 className="pt-1 text-sm font-semibold">{block.text}</h4>
    ) : (
      <h2 className="pt-3 text-lg font-semibold tracking-tight">{block.text}</h2>
    );
  }
  if (block.kind === "text") {
    return <p className="max-w-4xl text-sm text-ink-muted"><Words text={block.text} /></p>;
  }
  if (block.kind === "list") {
    const items = block.items.filter((item) => showDone || !item.done);
    return items.length === 0 ? null : (
      <ul className="max-w-4xl space-y-1.5 text-sm">
        {items.map((item, i) => (
          <li key={i} className={`flex gap-2 ${item.nested ? "pl-6" : ""}`}>
            {item.done === null ? <span aria-hidden>•</span> : <Tick done={item.done} />}
            <span className="min-w-0"><Words text={item.text} /></span>
          </li>
        ))}
      </ul>
    );
  }
  const rows = block.rows.filter((row) => showDone || !row.done);
  return rows.length === 0 ? null : (
    // The table scrolls in its own box when the page is narrower than its columns need.
    <Card className="max-w-full overflow-x-auto" tabIndex={0} role="group" aria-label={`Table: ${block.head.join(", ")}`}>
      <table className="cv-ledger-table" style={{ minWidth: `${Math.min(block.head.length * 9, 56)}rem` }}>
        <thead>
          <tr>{block.head.map((name, at) => <th key={at}>{name}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.cells.map((cell, at) => (
                <td key={at} className="whitespace-normal! align-top">
                  {at === 0 && row.done !== null ? <Tick done={row.done} /> : <Words text={cell} />}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
};
