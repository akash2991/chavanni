import React, { useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { Button, Callout } from "../../components/ui";
import { Part } from "../components/PlainMarkdown";
import { LoadError } from "../components/LoadError";
import { useLoaded } from "../hooks/useLoaded";
import { readMarkdown, type Block } from "../lib/plainMarkdown";

const openIn = (block: Block) =>
  block.kind === "table" ? block.rows.filter((r) => r.done === false).length
    : block.kind === "list" ? block.items.filter((i) => i.done === false).length : 0;

/** Temporary: `MISSING.md` from the data folder as a page. Changing the file changes the page. */
export const MissingPage: React.FC<{ privacy: boolean }> = ({ privacy }) => {
  const { data, failed, retry } = useLoaded<components["schemas"]["OwnNoteResponse"]>("/api/missing-files", 0);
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
