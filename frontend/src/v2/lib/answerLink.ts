/** A question to open on Answers, named by a link on another page just before it goes there. */
let wanted: string | null = null;

export const askFor = (key: string) => {
  wanted = key;
};

/** The question a link asked for, once. */
export function takeAsked(): string | null {
  const key = wanted;
  wanted = null;
  return key;
}
