import React, { useState } from "react";
import { useLoaded } from "../../hooks/useLoaded";
import { LoadError } from "../LoadError";
import { AmountForm } from "./LoanForm";
import { loanTitle, type Loans } from "./loanText";
import { OwnersForm, PropertyCard } from "./PropertyCard";

/** In a holding's panel, when it is a property: its value, owners, costs and loans. */
export const PropertyDetail: React.FC<{
  instrumentId: number;
  /** The person chosen in the header, or "" for the family. */
  panId: string;
  privacy: boolean;
  /** Reloads every figure. */
  onChanged: () => Promise<void>;
}> = ({ instrumentId, panId, privacy, onChanged }) => {
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState<"owners" | "value" | null>(null);
  const { data, failed, retry } = useLoaded<Loans>(
    `/api/loans${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}`,
    version
  );
  if (failed) return <LoadError title="The property couldn't be loaded" message={failed} onRetry={retry} />;
  const home = data?.properties.find((p) => p.instrument_id === instrumentId);
  if (!data || !home) return null;
  const close = () => setOpen(null);
  const saved = () => {
    close();
    setVersion((n) => n + 1);
    void onChanged();
  };
  return (
    <>
      <PropertyCard
        home={home}
        loans={data.loans.filter((l) => l.property_id === instrumentId).map((l) => loanTitle(l, privacy))}
        privacy={privacy}
        onTask={setOpen}
      />
      {open === "value" && (
        <AmountForm
          title="What it is worth"
          about={home.name}
          amountLabel="Whole property (₹)"
          url={`/api/loans/properties/${instrumentId}/value`}
          body={(as_of, value) => ({ as_of, value })}
          onClose={close}
          onSaved={saved}
        />
      )}
      {open === "owners" && <OwnersForm home={home} people={data.people} onClose={close} onSaved={saved} />}
    </>
  );
};
