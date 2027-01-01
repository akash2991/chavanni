import { fireEvent, screen } from "@testing-library/react";

/** Open a part of a long page from its strip, by the start of its name. */
export function openPart(name: string) {
  const parts = screen.getAllByTestId("section-strip").flatMap((strip) => [...strip.querySelectorAll<HTMLElement>("button, [role=tab]")]);
  const part = parts.find((one) => one.textContent?.startsWith(name));
  if (!part) throw new Error(`No part named ${name}`);
  fireEvent.click(part);
}
