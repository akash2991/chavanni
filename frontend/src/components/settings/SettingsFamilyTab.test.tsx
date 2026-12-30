import React, { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { SettingsFamilyTab } from "./SettingsFamilyTab";

type AccountDto = components["schemas"]["AccountDto"];
type Props = React.ComponentProps<typeof SettingsFamilyTab>;

const pans = [
  { pan: "ABCDE1234F", pan_id: "p000000000001", label: "Asha", is_primary: true },
  { pan: "FGHIJ5678K", pan_id: "p000000000002", label: "Ravi", is_primary: false },
];

function account(overrides: Partial<AccountDto>): AccountDto {
  return {
    id: 1,
    kind: "demat",
    institution: "Zerodha",
    external_id: "Z001",
    owner_pan: "ABCDE1234F",
    status: "active",
    settles_into_account_id: null,
    demat_choices: [],
    folio_links: [],
    is_foreign_broker: false,
    ...overrides,
  } as AccountDto;
}

function Family({
  accounts = [],
  onUpsertPan = vi.fn(async () => {}),
  onReassignAccountPan = vi.fn(async () => {}),
}: Partial<Props>) {
  const [panForm, setPanForm] = useState<Props["panForm"]>({
    pan: "",
    label: "",
    isPrimary: null,
  });
  const [acctPanDraft, setAcctPanDraft] = useState<Record<number, string>>({});
  return (
    <SettingsFamilyTab
      pans={pans}
      accounts={accounts}
      privacy
      panForm={panForm}
      setPanForm={setPanForm}
      acctPanDraft={acctPanDraft}
      setAcctPanDraft={setAcctPanDraft}
      onUpsertPan={onUpsertPan}
      onReassignAccountPan={onReassignAccountPan}
      onSetAccountLink={vi.fn(async () => {})}
      setErrMsg={vi.fn()}
      setStatusMsg={vi.fn()}
    />
  );
}

describe("SettingsFamilyTab", () => {
  it("shows an existing member's role while renaming and leaves it alone unless changed", async () => {
    const user = userEvent.setup();
    const onUpsertPan = vi.fn(async () => {});
    render(<Family onUpsertPan={onUpsertPan} />);
    const pan = screen.getByLabelText("PAN (10 chars)");
    const primary = () =>
      screen.getByRole("checkbox", { name: "Primary" }).getAttribute("aria-checked");

    await user.type(pan, "abcde1234f");
    expect(screen.getByRole("status").textContent).toContain("Asha");
    expect(primary()).toBe("true");
    await user.type(screen.getByLabelText("Member label"), "Asha S");
    await user.click(screen.getByRole("button", { name: "Save PAN" }));
    expect(onUpsertPan).toHaveBeenLastCalledWith("ABCDE1234F", "Asha S", null);

    // A choice made for one PAN is dropped when another is typed over it.
    await user.type(pan, "PQRST6789K");
    expect(screen.queryByRole("status")).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: "Primary" }));
    expect(primary()).toBe("true");
    await user.clear(pan);
    await user.type(pan, "FGHIJ5678K");
    expect(primary()).toBe("false");
    await user.type(screen.getByLabelText("Member label"), "Ravi K");
    await user.click(screen.getByRole("button", { name: "Save PAN" }));
    expect(onUpsertPan).toHaveBeenLastCalledWith("FGHIJ5678K", "Ravi K", null);

    // A choice made for the saved PAN is sent.
    await user.type(pan, "FGHIJ5678K");
    await user.click(screen.getByRole("checkbox", { name: "Primary" }));
    await user.type(screen.getByLabelText("Member label"), "Ravi K");
    await user.click(screen.getByRole("button", { name: "Save PAN" }));
    expect(onUpsertPan).toHaveBeenLastCalledWith("FGHIJ5678K", "Ravi K", true);
  });

  it("keeps full PANs out of the page and still reassigns to the chosen person", async () => {
    const user = userEvent.setup();
    const onReassignAccountPan = vi.fn(async () => {});
    const { container } = render(
      <Family accounts={[account({})]} onReassignAccountPan={onReassignAccountPan} />
    );
    const owner = screen.getByRole("combobox", { name: "Owner PAN for Zerodha Z001" });
    expect((owner as HTMLSelectElement).value).toBe("p000000000001");
    // The form's placeholder is a sample PAN, so only the tables are checked.
    for (const table of container.querySelectorAll("table")) {
      for (const p of pans) expect(table.innerHTML).not.toContain(p.pan);
    }

    await user.selectOptions(owner, "p000000000002");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    expect(onReassignAccountPan).toHaveBeenCalledWith(1, "FGHIJ5678K");
  });

  it("asks for a settlement demat only for Indian broker accounts", () => {
    render(
      <Family
        accounts={[
          account({}),
          account({
            id: 2,
            kind: "broker",
            institution: "E*TRADE",
            external_id: "ETRADE-01",
            is_foreign_broker: true,
          }),
        ]}
      />
    );
    expect(screen.getByRole("combobox", { name: "Settles into for Zerodha Z001" })).toBeTruthy();
    const foreign = screen.getByText(/ETRADE-01/).closest("tr") as HTMLElement;
    expect(within(foreign).queryByRole("combobox", { name: /Settles into/ })).toBeNull();
  });
});
