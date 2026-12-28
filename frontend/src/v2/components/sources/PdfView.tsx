import React, { useEffect, useState } from "react";
import type { components } from "../../../api/schema";
import { LoadError } from "../LoadError";
import { Button, Callout, cx, Field, Input, Spinner } from "../../../components/ui";
import { Reading } from "./Reading";
import { postOriginal } from "./postOriginal";

type Page = components["schemas"]["OriginalPageDto"];

/** A PDF, one page at a time, as pictures drawn by the server. */
export const PdfView: React.FC<{ fileId: string; startAt?: number; full: boolean }> = ({ fileId, startAt, full }) => {
  // The password lives only here: closing the file forgets it.
  const [ask, setAsk] = useState<{ page?: number; password?: string }>({ page: startAt });
  const [page, setPage] = useState<Page | null>(null);
  const [found, setFound] = useState<number[]>([]);
  const [typed, setTyped] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    postOriginal<Page>(fileId, "page", ask, controller.signal)
      .then((next) => {
        setPage(next);
        if (ask.page === undefined) setFound(next.found);
      })
      .catch((err) => {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "The server did not answer.");
      })
      .finally(() => !controller.signal.aborted && setLoading(false));
    return () => controller.abort();
  }, [fileId, ask, attempt]);

  if (error) {
    return <LoadError title="This page couldn't be shown" message={error} onRetry={() => setAttempt((n) => n + 1)} />;
  }
  if (!page) return <Reading />;
  if (page.needs_password) {
    return (
      <form
        className="max-w-sm space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          setAsk({ ...ask, password: typed });
          setTyped("");
        }}
      >
        <Field
          label="PDF password"
          description="Used only to show this file now. It isn't saved."
          error={ask.password !== undefined && !loading ? "That password didn't open the file. Try again." : undefined}
        >
          <Input type="password" autoComplete="off" maxLength={200} value={typed} onChange={(e) => setTyped(e.target.value)} />
        </Field>
        <Button type="submit" variant="primary" loading={loading} disabled={!typed}>Open</Button>
      </form>
    );
  }
  const number = page.page ?? 1;
  const pages = page.pages ?? 1;
  const go = (to: number) => setAsk({ ...ask, page: to });
  return (
    <>
      {/^event-/.test(fileId) && (
        <Callout tone="info">
          {found.length === 1
            ? `This transaction is on page ${found[0]}.`
            : found.length > 1
              ? `This transaction may be on any of these pages: ${found.join(", ")}.`
              : "The page this transaction is on couldn't be found, so the file opens at the start."}
        </Callout>
      )}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Button size="sm" disabled={loading || number <= 1} onClick={() => go(number - 1)}>Previous page</Button>
        <span role="status">Page {number} of {pages}</span>
        <Button size="sm" disabled={loading || number >= pages} onClick={() => go(number + 1)}>Next page</Button>
        {loading && <Spinner />}
      </div>
      <div
        className="min-h-0 flex-1 overflow-auto rounded-box border border-rule bg-surface-sunken p-2"
        tabIndex={0}
        role="region"
        aria-label="PDF page"
      >
        <img
          src={`data:image/png;base64,${page.png_base64}`}
          alt={`Page ${number} of ${pages}. Download the original to read its text with a screen reader.`}
          className={cx("mx-auto block", full ? "max-w-none" : "w-full max-w-4xl")}
        />
      </div>
    </>
  );
};
