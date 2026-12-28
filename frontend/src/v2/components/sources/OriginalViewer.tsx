import React, { useContext, useEffect, useState } from "react";
import type { components } from "../../../api/schema";
import { useLoaded } from "../../hooks/useLoaded";
import { apiBlob } from "../../../lib/api";
import { downloadBlob } from "../../../lib/download";
import { maskPanText } from "../../../lib/pan";
import { LoadError } from "../LoadError";
import { QualityUiContext } from "../../../components/common/QualityBadge";
import { Button, Callout, cx, Dialog } from "../../../components/ui";
import { Download, EyeOff } from "../../../components/ui/icons";
import { PdfView } from "./PdfView";
import { Reading } from "./Reading";
import { SheetView } from "./SheetView";

type Info = components["schemas"]["OriginalInfoDto"];

// Some themes centre a dialog by moving it up by half its height; these set their own top.
const WINDOW = "top-[4vh] translate-y-0 flex h-[92vh] max-h-[92vh] w-[min(1100px,calc(100vw-16px))] max-w-none flex-col p-4";
const WHOLE_SCREEN = "top-0 translate-y-0 flex h-dvh max-h-dvh w-screen max-w-none flex-col rounded-none p-3";

/** The original file, read-only. The server sends text and pictures, so nothing in the file can run. */
const OriginalViewer: React.FC<{ fileId: string; row?: number; sheet?: string; page?: number; onClose: () => void }> = ({
  fileId, row, sheet, page, onClose,
}) => {
  const { privacy } = useContext(QualityUiContext);
  const { data: info, failed, retry } = useLoaded<Info>(`/api/originals/${encodeURIComponent(fileId)}`, 0);
  const [full, setFull] = useState(false);
  const [showAnyway, setShowAnyway] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  // Turning privacy mode on again hides the file again.
  useEffect(() => setShowAnyway(false), [privacy]);

  const name = info?.file_name ? maskPanText(info.file_name) : null;
  const download = async () => {
    setDownloading(true);
    setDownloadError(null);
    try {
      downloadBlob(await apiBlob(`/api/originals/${encodeURIComponent(fileId)}/download`), name ?? "original");
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : "The file couldn't be downloaded.");
    } finally {
      setDownloading(false);
    }
  };

  let body: React.ReactNode;
  if (failed) body = <LoadError title="The file couldn't be opened" message={failed} onRetry={retry} />;
  else if (!info) body = <Reading />;
  else if (info.problem) body = <Callout tone="warning">{info.problem}</Callout>;
  else if (privacy && !showAnyway) {
    body = (
      <Callout
        tone="info"
        title="Hidden in privacy mode"
        action={
          <Button size="sm" icon={<EyeOff />} onClick={() => setShowAnyway(true)}>
            Show anyway
          </Button>
        }
      >
        The original shows PANs, account numbers and amounts in full.
      </Callout>
    );
  } else if (info.format === "pdf") body = <PdfView fileId={fileId} startAt={page} full={full} />;
  else body = <SheetView fileId={fileId} row={row} sheet={sheet} />;

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={<span className="break-words [overflow-wrap:anywhere]">{name ?? "Original file"}</span>}
      className={cx(full ? WHOLE_SCREEN : WINDOW, "[&>*:last-child]:min-h-0 [&>*:last-child]:flex-1")}
    >
      <div className="flex h-full min-h-0 flex-col gap-3">
        {info && !info.problem && (
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" icon={<Download />} loading={downloading} onClick={() => void download()}>
              Download original
            </Button>
            <Button size="sm" aria-pressed={full} onClick={() => setFull(!full)}>
              {full ? "Smaller window" : "Open full size"}
            </Button>
          </div>
        )}
        {downloadError && <Callout tone="error">{downloadError}</Callout>}
        {body}
      </div>
    </Dialog>
  );
};

export default OriginalViewer;
