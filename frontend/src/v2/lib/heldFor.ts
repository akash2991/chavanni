const MONTH = 365.25 / 12;

/** A number of days as years and months, such as "1 y 7 m". Less than a year never reads as one. */
export function heldFor(days: number): string {
  if (days < 45) return `${days} ${days === 1 ? "day" : "days"}`;
  const months = days < 365 ? Math.min(11, Math.round(days / MONTH)) : Math.max(12, Math.round(days / MONTH));
  const [y, m] = [Math.floor(months / 12), months % 12];
  return [y > 0 && `${y} y`, m > 0 && `${m} m`].filter(Boolean).join(" ");
}
