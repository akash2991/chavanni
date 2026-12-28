import React, { useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { Button, Callout, Card } from "../../components/ui";
import { LoadError } from "../components/LoadError";
import { useLoaded } from "../hooks/useLoaded";
import { readMarkdown, type Block } from "../lib/plainMarkdown";

/** Bold and code. Everything else is plain text, so nothing in the file can run. */
const Words: React.FC<{ text: string }> = ({ text }) => (
  <>
    {text.split(/(\*\*.+?\*\*|`[^`]+`)/).map((part, i) =>
      part.startsWith("**") ? (
        <strong key={i}>{part.slice(2, -2)}</strong>
      ) : part.startsWith("`") ? (
        <code key={i} className="break-all">{part.slice(1, -1)}</code>
      ) : (
        part
      )
    )}
  </>
);

const Tick: React.FC<{ done: boolean }> = ({ done }) => (
  <span className={done ? "text-gain" : "text-warning"}>
    <span aria-hidden>{done ? "☑" : "☐"}</span>
    <span className="sr-only">{done ? "Added" : "Still missing"}</span>
  </span>
);

const Part: React.FC<{ block: Block; showDone: boolean }> = ({ block, showDone }) => {
  if (block.kind === "heading") {
    return <h2 className="pt-3 text-lg font-semibold tracking-tight">{block.text}</h2>;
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
    <Card className="overflow-x-auto" tabIndex={0}>
      <table className="cv-ledger-table">
        <thead>
          <tr>{block.head.map((name) => <th key={name}>{name}</th>)}</tr>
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

const openIn = (block: Block) =>
  block.kind === "table" ? block.rows.filter((r) => r.done === false).length
    : block.kind === "list" ? block.items.filter((i) => i.done === false).length : 0;

/** Temporary: `MISSING.md` from the data folder as a page. Changing the file changes the page. */
export const MissingPage: React.FC<{ privacy: boolean }> = ({ privacy }) => {
  const { data, failed, retry } = useLoaded<components["schemas"]["MissingFilesResponse"]>("/api/missing-files", 0);
  const [showDone, setShowDone] = useState(false);
  const blocks = useMemo(() => readMarkdown(data?.text ?? ""), [data]);
  const title = !privacy && blocks[0]?.kind === "heading" ? blocks[0].text : "What's still missing";
  if (failed) return <LoadError title="The list couldn't be opened" message={failed} onRetry={retry} />;
  if (!data) return <p role="status" className="text-sm text-ink-muted">Loading…</p>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {data.text !== null && !privacy && (
          <Button size="sm" aria-pressed={showDone} onClick={() => setShowDone((v) => !v)}>
            {showDone ? "Hide what's added" : "Show what's added"}
          </Button>
        )}
      </div>
      {data.text === null ? (
        <p className="text-sm text-ink-muted">There is no MISSING.md in the data folder.</p>
      ) : privacy ? (
        <Callout tone="info">Hidden in privacy mode: the list has amounts and names.</Callout>
      ) : (
        <>
          <p className="text-sm">{blocks.reduce((n, b) => n + openIn(b), 0)} still open</p>
          {blocks.slice(1).map((block, i) => <Part key={i} block={block} showDone={showDone} />)}
        </>
      )}
    </div>
  );
};
