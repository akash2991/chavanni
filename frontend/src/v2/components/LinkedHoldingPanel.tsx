import React from "react";
import { holdingFixIn } from "../../lib/holdingsPanel";
import { HoldingDetailPanel } from "../adapted/components/holdings/HoldingDetailPanel";

/** The holding panel, with the form open that the link leading here asks for. */
export const LinkedHoldingPanel: React.FC<
  Omit<React.ComponentProps<typeof HoldingDetailPanel>, "openFix"> & {
    /** The part of the link after "?". */
    fixLink: string | null;
  }
> = ({ fixLink, ...panel }) => (
  <HoldingDetailPanel {...panel} openFix={fixLink === null ? null : holdingFixIn(new URLSearchParams(fixLink))} />
);
