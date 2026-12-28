import React from "react";
import { Button, Callout, IconButton } from "../../../components/ui";
import { X } from "../../../components/ui/icons";
import type { Decisions } from "./useDecisions";

/** What the last answer did, with Undo, at the foot of the page. */
export const DecisionNotice: React.FC<{ decisions: Decisions }> = ({ decisions }) =>
  decisions.notice && (
    <div role="status" className="sticky bottom-20 z-(--z-lifted) lg:bottom-3">
      <Callout
        tone={decisions.notice.failed ? "error" : "success"}
        role="none"
        action={
          <span className="flex items-center gap-1">
            {decisions.notice.undo && (
              <Button size="sm" loading={decisions.busy} onClick={() => void decisions.undo(decisions.notice!.undo!)}>
                Undo
              </Button>
            )}
            <IconButton label="Close this message" size="sm" onClick={decisions.dismiss}>
              <X />
            </IconButton>
          </span>
        }
      >
        {decisions.notice.text}
      </Callout>
    </div>
  );
