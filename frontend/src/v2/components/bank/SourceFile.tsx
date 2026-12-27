import React from "react";
import { HIDDEN } from "./bankText";

export interface SourceFileProps {
  name: string;
  /** The original's SHA-256, which "View original" opens it by; null when it isn't known. */
  fileId: string | null;
  row?: number | null;
  privacy: boolean;
}

/** The file a payment, a record or an account came from, and its row. The one place that shows it. */
export const SourceFile: React.FC<SourceFileProps> = ({ name, row = null, privacy }) => (
  <span className="break-words [overflow-wrap:anywhere]">
    {privacy ? HIDDEN : name}
    {row !== null && `, row ${row}`}
  </span>
);
