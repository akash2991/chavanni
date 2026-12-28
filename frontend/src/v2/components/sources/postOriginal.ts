import { apiJson } from "../../../lib/api";

/** Ask for part of an original. What is typed goes in the body: servers log addresses. */
export function postOriginal<T>(
  fileId: string,
  part: "rows" | "find" | "page",
  body: object,
  signal?: AbortSignal,
): Promise<T> {
  return apiJson<T>(`/api/originals/${encodeURIComponent(fileId)}/${part}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
}
