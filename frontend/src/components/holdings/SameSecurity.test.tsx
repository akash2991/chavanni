import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { SameSecurity } from "./SameSecurity";

type Detail = components["schemas"]["HoldingDetailResponse"];

afterEach(() => vi.unstubAllGlobals());

const GOLD = { isin: "IN0020150101", name: "SGB 2.75% FEB 2024", symbol_matches: true };
const OTHER = { isin: "IN0020150085", name: "SGB NOV 2023", symbol_matches: false };

const show = (fields: Partial<Detail>, response = new Response("{}")) => {
  const fetcher = vi.fn(async (_url: string, _init?: RequestInit) => response);
  vi.stubGlobal("fetch", fetcher);
  const onReview = vi.fn();
  const onChanged = vi.fn(async () => undefined);
  const detail = { holding: { instrument_id: 7 }, ...fields } as Detail;
  render(<SameSecurity detail={detail} onReview={onReview} onChanged={onChanged} />);
  return { fetcher, onReview, onChanged, user: userEvent.setup() };
};

it("shows nothing for a holding that has nothing to link", () => {
  show({ same_security_options: [], same_security_links: [] });
  expect(screen.queryByRole("region", { name: "Same security" })).toBeNull();
});

it("sends the holding the owner picks to the Inbox and opens it there", async () => {
  const { fetcher, onReview, user } = show(
    { same_security_options: [GOLD, OTHER] },
    new Response(JSON.stringify({ review_item_id: 42 }))
  );
  await user.click(screen.getByRole("button", { name: "Link to a holding with an ISIN" }));
  const review = screen.getByRole("button", { name: "Review in Inbox" }) as HTMLButtonElement;
  expect(review.disabled).toBe(true);
  const group = (name: string) => within(screen.getByRole("group", { name })).getAllByRole("option");
  expect(group("Same symbol").map((o) => o.textContent)).toEqual([`${GOLD.name} (${GOLD.isin})`]);
  expect(group("Can't be matched by symbol").map((o) => o.textContent)).toEqual([
    `${OTHER.name} (${OTHER.isin})`,
  ]);
  await user.selectOptions(screen.getByLabelText("Same security as"), GOLD.isin);
  await user.click(review);
  expect(onReview).toHaveBeenCalledWith(42);
  const [url, init] = fetcher.mock.calls[0]!;
  expect([url, init?.method, init?.body]).toEqual([
    "/api/holdings/7/same-security",
    "POST",
    JSON.stringify({ same_as_isin: GOLD.isin }),
  ]);
});

it("says why the two can't be linked and stays on the holding", async () => {
  const why = "Both holdings have the same trade in the same account.";
  const { onReview, user } = show(
    { same_security_options: [GOLD] },
    new Response(JSON.stringify({ detail: why }), { status: 400 })
  );
  await user.click(screen.getByRole("button", { name: "Link to a holding with an ISIN" }));
  await user.selectOptions(screen.getByLabelText("Same security as"), GOLD.isin);
  await user.click(screen.getByRole("button", { name: "Review in Inbox" }));
  expect(await screen.findByText(why)).toBeTruthy();
  expect(onReview).not.toHaveBeenCalled();
});

it("undoes a link from the holding that has the ISIN and reloads it", async () => {
  const { fetcher, onChanged, user } = show({
    same_security_links: [{ link_id: 9, name: "SGBFEB24-GB", ticker: "SGBFEB24-GB" }],
  });
  await user.click(screen.getByRole("button", { name: "Undo the link to SGBFEB24-GB" }));
  expect(fetcher.mock.calls[0]?.[0]).toBe("/api/same-security-links/9");
  expect(fetcher.mock.calls[0]?.[1]?.method).toBe("DELETE");
  expect(onChanged).toHaveBeenCalledOnce();
});
