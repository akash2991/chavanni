import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { SectionStrip } from "../components/SectionStrip";
import { sectionFromAddress, sectionParam, useSection } from "./section";

const PARTS = ["loans", "bank", "friends"] as const;

const Page = ({ page = "loans" }: { page?: string }) => {
  const [part, setPart] = useSection(page, PARTS);
  return (
    <div>
      <SectionStrip
        level="inner"
        label="Parts of Loans"
        current={part}
        onChoose={setPart}
        items={[
          { value: "loans" as const, label: "Loans", count: 4 },
          { value: "bank" as const, label: "Seen in the bank" },
          { value: "friends" as const, label: "Lent to friends" },
        ]}
      />
      <p>Open: {part}</p>
    </div>
  );
};

describe("the open part of a page", () => {
  beforeEach(() => {
    localStorage.clear();
    sectionFromAddress("#loans");
  });
  afterEach(cleanup);

  it("opens on the first part, which the address needn't name", () => {
    render(<Page />);
    expect(screen.queryByText("Open: loans")).toBeTruthy();
    expect(sectionParam("loans")).toBeNull();
  });

  it("puts a chosen part in the address and remembers it", async () => {
    const { unmount } = render(<Page />);
    await userEvent.click(screen.getByRole("button", { name: "Lent to friends" }));
    expect(screen.queryByText("Open: friends")).toBeTruthy();
    expect(sectionParam("loans")).toBe("sec=friends");
    // Another page's address never carries it.
    expect(sectionParam("bank")).toBeNull();
    unmount();
    expect(sectionParam("loans")).toBeNull();
    render(<Page />);
    expect(screen.queryByText("Open: friends")).toBeTruthy();
  });

  it("opens the part an address names, over the one remembered", () => {
    localStorage.setItem("chavanni_section_loans", "friends");
    sectionFromAddress("#loans?sec=bank");
    render(<Page />);
    expect(screen.queryByText("Open: bank")).toBeTruthy();
    expect(sectionParam("loans")).toBe("sec=bank");
  });

  it("follows Back to another part while the page is open", () => {
    render(<Page />);
    act(() => sectionFromAddress("#loans?sec=friends"));
    expect(screen.queryByText("Open: friends")).toBeTruthy();
  });

  it("ignores a part the page doesn't have, and one named for another page", () => {
    sectionFromAddress("#loans?sec=nothing");
    const first = render(<Page />);
    expect(screen.queryByText("Open: loans")).toBeTruthy();
    first.unmount();
    sectionFromAddress("#bank?sec=friends");
    render(<Page />);
    expect(screen.queryByText("Open: loans")).toBeTruthy();
  });

  it("shows no strip for a page with one part", () => {
    render(<SectionStrip level="inner" label="Parts" current="a" onChoose={() => undefined} items={[{ value: "a", label: "Only" }]} />);
    expect(screen.queryByRole("navigation")).toBeNull();
  });
});
