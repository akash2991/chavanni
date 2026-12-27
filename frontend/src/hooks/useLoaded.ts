import { useEffect, useState } from "react";
import { apiJson } from "../lib/api";

/** Load `url`; a new URL or token drops what the old one answered. */
export function useLoaded<T>(url: string, token: unknown) {
  const [loaded, setLoaded] = useState<{ url: string; data: T } | null>(null);
  const [error, setError] = useState<{ url: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    apiJson<T>(url, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setLoaded({ url, data });
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError({ url, message: err instanceof Error ? err.message : "The server did not answer." });
      });
    return () => controller.abort();
  }, [url, token, attempt]);
  // Never another person's figures while the new ones load, nor old ones after a failed refresh.
  const failed = error?.url === url ? error.message : null;
  return {
    failed,
    data: !failed && loaded?.url === url ? loaded.data : null,
    retry: () => setAttempt((n) => n + 1),
  };
}
