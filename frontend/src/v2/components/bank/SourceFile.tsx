import React from "react";
import { OriginalFileButton } from "../../../components/sources/OriginalFile";
import { HIDDEN } from "./bankText";

/** The file a payment, a record or an account came from, its row, and the way to open it. */
export const SourceFile: React.FC<{
  name: string;
  /** What the original opens by; null when no single file is known. */
  fileId: string | null;
  row?: number | null;
  privacy: boolean;
}> = ({ name, fileId, row = null, privacy }) => (
  <span className="break-words [overflow-wrap:anywhere]">
    {privacy ? HIDDEN : name}
    {row !== null && `, row ${row}`}{" "}
    {/* The viewer asks before it shows anything in privacy mode. */}
    {fileId !== null && <OriginalFileButton fileId={fileId} row={row ?? undefined} />}
  </span>
);
