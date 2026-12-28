/**
 * What the server answered for the figures now on screen, so a page opened again shows them at once
 * while it asks again. Kept in memory with the loaded data they belong to (`token`): new data has a
 * new token, and anything saved drops them all.
 */
let kept = new WeakMap<object, Map<string, unknown>>();
let saves = 0;

const isObject = (token: unknown): token is object => typeof token === "object" && token !== null;

/** Something was saved, so no earlier answer may stand for the current one. */
export function forgetAnswers(): void {
  saves += 1;
  kept = new WeakMap();
}

export function keptAnswer<T>(token: unknown, url: string): T | null {
  return isObject(token) ? ((kept.get(token)?.get(url) as T | undefined) ?? null) : null;
}

/** Call before asking; the function it returns keeps the answer unless something was saved since. */
export function answerKeeper(token: unknown, url: string): (data: unknown) => void {
  const asked = saves;
  return (data) => {
    if (!isObject(token) || asked !== saves) return;
    const answers = kept.get(token) ?? new Map<string, unknown>();
    kept.set(token, answers.set(url, data));
  };
}
