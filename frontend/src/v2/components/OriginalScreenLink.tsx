import React from "react";
import { Button } from "../../components/ui";
import { showOriginalScreens } from "../choice";

/** On a page of ours that stands in for one of upstream's. */
export const OriginalScreenLink: React.FC = () => (
  <div className="-mt-2 mb-1 flex justify-end">
    <Button variant="link" size="sm" onClick={showOriginalScreens}>
      Show original screen
    </Button>
  </div>
);
