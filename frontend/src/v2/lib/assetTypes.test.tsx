import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import { ManualEventPanel, type ManualPayload } from "../../components/holdings/ManualEventPanel";

const pans = [
  { pan: "ABCDE1234F", pan_id: "p1", label: "Primary", is_primary: true },
] as unknown as ComponentProps<typeof ManualEventPanel>["pans"];

it.each([
  ["property", "Plot in Pune"],
  ["esop", "Sample Ltd options"],
  ["pms", "Sample PMS"],
  ["cash", "Cash in hand"],
])("saves a %s as a custom asset of that type", async (choice, name) => {
  const onAdd = vi.fn(async (_payload: ManualPayload) => ({ account_label: "Manual · HOME-1" }));
  render(<ManualEventPanel open pans={pans} accounts={[]} onClose={vi.fn()} onAddManualEvent={onAdd} />);
  const kind = screen.getByLabelText("Asset kind") as HTMLSelectElement;
  fireEvent.change(kind, { target: { value: choice } });
  expect(kind.value).toBe(choice);
  fireEvent.change(screen.getByLabelText("Instrument name"), { target: { value: name } });
  fireEvent.change(screen.getByLabelText("Price / NAV"), { target: { value: "100000" } });
  fireEvent.change(screen.getByPlaceholderText("Enter amount"), { target: { value: "100000" } });
  fireEvent.click(screen.getByRole("button", { name: "Save transaction" }));
  await waitFor(() => expect(onAdd).toHaveBeenCalledTimes(1));
  expect(onAdd.mock.calls[0][0]).toMatchObject({ kind: "custom", asset_type: choice, name });
});
