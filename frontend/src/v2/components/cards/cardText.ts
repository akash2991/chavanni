import type { components } from "../../../api/schema";
import { digitsHidden } from "../bank/bankText";

export type Cards = components["schemas"]["CardsResponse"];
export type Card = Cards["cards"][number];
export type CardPayment = Cards["payments"][number];

/** A card by what its payments say. */
export function cardName(card: Pick<Card, "bank" | "last4" | "through">, privacy: boolean): string {
  if (card.last4) return digitsHidden(`${card.bank || "Card"} ••${card.last4}`, privacy);
  if (card.bank) return card.bank.endsWith("Card") ? card.bank : `${card.bank} card`;
  return card.through ? `Card paid through ${card.through}` : "Card not named";
}

/** What the payments leave out about which card it is, or "" when they say it all. */
export function cardUnknown({ bank, last4 }: Pick<Card, "bank" | "last4">): string {
  if (bank && last4) return "";
  if (bank) return "Last four digits not known";
  return last4 ? "Bank not known" : "Bank and last four digits not known";
}

/** The name on a chart, where two people's cards can have the same one. */
export const cardKey = (card: Card, cards: Card[], privacy: boolean) => {
  const name = cardName(card, privacy);
  const same = cards.some((c) => c.id !== card.id && cardName(c, privacy) === name);
  return same ? `${name}, ${card.payers.map((p) => p.owner_label).join(" and ")}` : name;
};
