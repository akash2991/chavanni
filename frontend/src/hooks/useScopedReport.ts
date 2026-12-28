import { useLoaded } from "./useLoaded";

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
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  return useLoaded<T>(wanted ? `${path}?${qs}` : null, refreshToken);
}
