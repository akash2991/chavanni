import React, { Suspense, useState } from "react";
import { PageLoadErrorBoundary } from "../../../components/common/PageLoadError";
import { Button, IconButton } from "../../../components/ui";
import { FileText } from "../../../components/ui/icons";

// The viewer loads when a file is first opened, so no page is bigger for having the button.
const OriginalViewer = React.lazy(() => import("./OriginalViewer"));

interface OriginalFileButtonProps {
  /**
   * From the API's `file_id`, or an id you already have: `import-3`, `bank-5` (a statement),
   * `event-90` (a ledger transaction) or `txn-812` (a bank transaction). The last two find their row.
   */
  fileId: string;
  /** Counts from 1, as in Excel. */
  row?: number;
  sheet?: string;
  /** Only the icon, for a table's Action column. */
  compact?: boolean;
}

/** Opens the file something came from, as it was imported. */
export const OriginalFileButton: React.FC<OriginalFileButtonProps> = ({ fileId, row, sheet, compact }) => {
  const [open, setOpen] = useState(false);
  const label = row ? `View row ${row} in the original` : "View original";
  return (
    <>
      {compact ? (
        <IconButton size="sm" label={label} onClick={() => setOpen(true)}>
          <FileText />
        </IconButton>
      ) : (
        <Button variant="link" size="sm" onClick={() => setOpen(true)}>
          {label}
        </Button>
      )}
      {open && (
        <PageLoadErrorBoundary>
          <Suspense fallback={null}>
            <OriginalViewer fileId={fileId} row={row} sheet={sheet} onClose={() => setOpen(false)} />
          </Suspense>
        </PageLoadErrorBoundary>
      )}
    </>
  );
};
