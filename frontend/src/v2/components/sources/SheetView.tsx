import React, { useEffect, useRef, useState } from "react";
import type { components } from "../../../api/schema";
import { LoadError } from "../LoadError";
import { Button, Callout, cx, IconButton, Input, Tabs } from "../../../components/ui";
import { ChevronDown, ChevronUp, Search } from "../../../components/ui/icons";
import { Reading } from "./Reading";
import { postOriginal } from "./postOriginal";

type Page = components["schemas"]["OriginalRowsDto"];
type Found = components["schemas"]["OriginalFindDto"];

/** A, B … Z, AA, as Excel names its columns. */
export function columnName(index: number): string {
  let name = "";
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) {
    name = String.fromCharCode(65 + ((n - 1) % 26)) + name;
  }
  return name;
}

const count = (n: number, one: string) => `${n.toLocaleString("en-IN")} ${one}${n === 1 ? "" : "s"}`;

/** An Excel or CSV file as a table of plain text, one page of rows at a time. */
export const SheetView: React.FC<{ fileId: string; row?: number; sheet?: string }> = ({ fileId, row, sheet }) => {
  const [ask, setAsk] = useState<{ sheet?: string; start?: number; row?: number }>({ sheet, row });
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [text, setText] = useState("");
  const [hits, setHits] = useState<(Found & { at: number; text: string }) | null>(null);
  // The row to scroll to and mark strongest: the one asked for, then the search's.
  const [target, setTarget] = useState<number | null>(row ?? null);
  const targetRow = useRef<HTMLTableRowElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    setError(null);
    postOriginal<Page>(fileId, "rows", ask, controller.signal)
      .then((next) => {
        setPage(next);
        setTarget((now) => now ?? next.found[0] ?? null);
      })
      .catch((err) => {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "The server did not answer.");
      });
    return () => controller.abort();
  }, [fileId, ask, attempt]);
  useEffect(() => {
    targetRow.current?.scrollIntoView?.({ block: "center" });
  }, [page, target]);

  if (error && !page) {
    return <LoadError title="The file couldn't be shown" message={error} onRetry={() => setAttempt((n) => n + 1)} />;
  }
  if (!page) return <Reading />;

  const last = page.start + page.rows.length - 1;
  const go = (start: number) => setAsk({ sheet: page.sheet, start });
  const goToHit = (found: Found & { text: string }, at: number) => {
    const next = found.rows[at];
    setHits({ ...found, at });
    if (next === undefined) return;
    setTarget(next);
    if (next < page.start || next > last) go(next);
  };
  const search = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!text.trim()) return setHits(null);
    // Enter again goes to the next one.
    if (hits?.text === text && hits.rows.length > 0) return goToHit(hits, (hits.at + 1) % hits.rows.length);
    try {
      const found = await postOriginal<Found>(fileId, "find", { sheet: page.sheet, text });
      goToHit({ ...found, text }, 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The search didn't work.");
    }
  };
  const openSheet = (name: string) => {
    setHits(null);
    setTarget(null);
    setAsk({ sheet: name, start: 1 });
  };
  const lookedFor = row !== undefined || /^(event|txn|transfer)-/.test(fileId);
  const marked = new Set(page.found);
  const columns = Array.from({ length: page.column_count }, (_, i) => i);
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        {page.sheets.length > 1 && (
          <Tabs
            label="Sheets"
            value={page.sheet}
            onValueChange={openSheet}
            items={page.sheets.map((name) => ({ value: name, label: name }))}
          />
        )}
        <form className="flex min-w-56 flex-1 items-center gap-1 sm:max-w-sm" onSubmit={(e) => void search(e)}>
          <Input
            size="sm"
            aria-label="Search in this sheet"
            placeholder="Search in this sheet"
            maxLength={200}
            autoComplete="off"
            icon={<Search />}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <Button size="sm" type="submit">Find</Button>
        </form>
        {hits && (
          <div className="flex items-center gap-1 text-sm" role="status">
            {hits.total === 0 ? "Not found" : `${hits.at + 1} of ${count(hits.total, "row")}`}
            {hits.rows.length > 1 && (
              <>
                <IconButton
                  size="sm" label="Previous match"
                  onClick={() => goToHit(hits, (hits.at - 1 + hits.rows.length) % hits.rows.length)}
                >
                  <ChevronUp />
                </IconButton>
                <IconButton size="sm" label="Next match" onClick={() => goToHit(hits, (hits.at + 1) % hits.rows.length)}>
                  <ChevronDown />
                </IconButton>
              </>
            )}
          </div>
        )}
      </div>
      {error && <Callout tone="error">{error}</Callout>}
      {page.has_macros && <Callout tone="warning">This file has macros. They weren&apos;t run and never are here.</Callout>}
      {lookedFor && page.found.length === 0 && !hits && page.start === 1 && (
        <Callout tone="info">The row this came from couldn&apos;t be found in the file, so it opens at the top.</Callout>
      )}
      {page.found.length > 1 && (
        <Callout tone="info">{page.found.length} rows fit this transaction equally well, so each is marked.</Callout>
      )}
      <div
        className="min-h-0 flex-1 overflow-auto rounded-box border border-rule"
        tabIndex={0}
        role="region"
        aria-label={page.sheet ? `Sheet ${page.sheet}` : "File contents"}
      >
        <table className="border-separate border-spacing-0 text-xs">
          <thead className="sticky top-0 z-(--z-sticky-head) bg-surface-sunken text-ink-muted">
            <tr>
              <th scope="col" className="sticky left-0 border-r border-b border-rule-strong bg-surface-sunken px-2 py-1">
                Row
              </th>
              {columns.map((c) => (
                <th key={c} scope="col" className="border-r border-b border-rule-strong px-2 py-1 text-left font-normal">
                  {columnName(c)}
                  {page.heading[c] && <div className="w-max max-w-44 sm:max-w-80 font-semibold break-words text-ink">{page.heading[c]}</div>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {page.rows.map((cells, i) => {
              const number = page.start + i;
              const isTarget = number === target;
              return (
                <tr
                  key={number}
                  ref={isTarget ? targetRow : undefined}
                  aria-current={isTarget || undefined}
                  className={cx((isTarget || marked.has(number)) && "bg-accent-soft")}
                >
                  <th
                    scope="row"
                    className={cx(
                      "sticky left-0 border-r border-b border-rule bg-surface-sunken px-2 py-1 text-right font-normal text-ink-muted",
                      isTarget && "bg-accent text-accent-ink",
                    )}
                  >
                    {number}
                  </th>
                  {columns.map((c) => (
                    <td key={c} className="border-r border-b border-rule px-2 py-1 align-top">
                      <div className="w-max max-w-44 sm:max-w-80 whitespace-pre-wrap break-words">{cells[c]}</div>
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-ink-muted">
        <span>
          {page.row_count === 0
            ? "This sheet is empty"
            : `Rows ${page.start.toLocaleString("en-IN")} to ${last.toLocaleString("en-IN")} of ${page.row_count.toLocaleString("en-IN")}`}
        </span>
        {page.row_count > page.rows.length && (
          <span className="flex gap-2">
            <Button size="sm" disabled={page.start === 1} onClick={() => go(page.start - 1)}>Previous rows</Button>
            <Button size="sm" disabled={last >= page.row_count} onClick={() => go(last + 1)}>Next rows</Button>
          </span>
        )}
      </div>
    </>
  );
};
