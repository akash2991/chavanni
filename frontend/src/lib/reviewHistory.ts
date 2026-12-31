/** Narrower than this, a request opens over the Inbox list instead of beside it. */
export const ONE_AT_A_TIME = "(max-width: 1023.98px)";

/** The request this browser history entry has open over the list. */
export const openInHistory = (): number | null => {
  const open: unknown = (window.history.state as { reviewItem?: unknown } | null)?.reviewItem;
  return typeof open === "number" ? open : null;
};

/** Add the Inbox to the browser's history with this request open, before showing the page. */
export function pushReviewItem(id: number): void {
  const address = "#inbox?tab=review";
  // Closing a request that covers the list goes Back, which must lead to the list.
  if (window.matchMedia(ONE_AT_A_TIME).matches) window.history.pushState(null, "", address);
  window.history.pushState({ reviewItem: id }, "", address);
}
