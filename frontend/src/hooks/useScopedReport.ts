import { useEffect, useState } from "react";
import { apiJson } from "../lib/api";

export interface ScopedReport<T> {
  /** Null while loading, after a failure, and for a moment after the scope changes. */
  data: T | null;
  failed: string | null;
  retry: () => void;
}

/** A report of one person and asset filter that loads apart from the page's own data. */
export function useScopedReport<T>({
  path,
  panId,
  bucket,
  refreshToken,
  wanted,
}: {
  path: string;
  panId: string;
  bucket: string;
  /** Changes when the page's own data is loaded again, so this follows an import or an edit. */
  refreshToken: unknown;
  wanted: boolean;
}): ScopedReport<T> {
  const scope = `${panId}|${bucket}`;
  const [loaded, setLoaded] = useState<{ scope: string; data: T } | null>(null);
  const [error, setError] = useState<{ scope: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!wanted) return;
    const controller = new AbortController();
    const qs = new URLSearchParams({ bucket });
    if (panId) qs.set("pan_id", panId);
    apiJson<T>(`${path}?${qs}`, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setLoaded({ scope, data });
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError({ scope, message: err instanceof Error ? err.message : "The server did not answer." });
      });
    return () => controller.abort();
  }, [wanted, path, scope, panId, bucket, refreshToken, attempt]);

  // Never another person's figures while the new ones load, nor old ones after a failed refresh.
  const failed = error?.scope === scope ? error.message : null;
  return {
    data: !failed && loaded?.scope === scope ? loaded.data : null,
    failed,
    retry: () => setAttempt((n) => n + 1),
  };
}
