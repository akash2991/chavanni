import { useEffect, useState } from "react";
import { answerKeeper, keptAnswer } from "../lib/answers";
import { apiJson } from "../../lib/api";

/** What a panel that loads apart from the page's own data gets. */
export interface ScopedReport<T> {
  /** Null while loading, after a failure, and for a moment after the scope changes. */
  data: T | null;
  failed: string | null;
  retry: () => void;
}

/**
 * Load `url`; a new URL or token drops what the old one answered. With an object as token, such as
 * the page's own data, a page opened again starts from its last answer and still asks again. A null
 * `url` loads nothing. `load` reads something other than the JSON of `url`.
 */
export function useLoaded<T>(
  url: string | null,
  token: unknown,
  load: (url: string, init: RequestInit) => Promise<T> = apiJson
) {
  const [loaded, setLoaded] = useState<{ url: string; data: T } | null>(null);
  const [error, setError] = useState<{ url: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (url === null) return;
    const controller = new AbortController();
    const keep = answerKeeper(token, url);
    load(url, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        keep(data);
        setLoaded({ url, data });
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError({ url, message: err instanceof Error ? err.message : "The server did not answer." });
      });
    return () => controller.abort();
  }, [url, token, load, attempt]);
  // Never another person's figures while the new ones load, nor old ones after a failed refresh.
  const failed = url !== null && error?.url === url ? error.message : null;
  const last = loaded !== null && loaded.url === url ? loaded.data : null;
  return {
    failed,
    data: failed || url === null ? null : (last ?? keptAnswer<T>(token, url)),
    retry: () => setAttempt((n) => n + 1),
  };
}
