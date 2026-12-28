import React from "react";
import { Button } from "../../components/ui";

/** Back and forward through a long list, with where you are in it. Nothing when one page holds it all. */
export const Pager: React.FC<{
  label: string;
  offset: number;
  size: number;
  total: number;
  onOffset: (offset: number) => void;
  back?: string;
  forward?: string;
}> = ({ label, offset, size, total, onOffset, back = "Previous", forward = "Next" }) =>
  total <= size ? null : (
    <nav aria-label={label} className="flex flex-wrap items-center gap-2 text-sm text-ink-muted">
      <Button size="sm" disabled={offset === 0} onClick={() => onOffset(Math.max(0, offset - size))}>
        {back}
      </Button>
      <Button size="sm" disabled={offset + size >= total} onClick={() => onOffset(offset + size)}>
        {forward}
      </Button>
      <span role="status">
        {(offset + 1).toLocaleString("en-IN")} to {Math.min(offset + size, total).toLocaleString("en-IN")} of{" "}
        {total.toLocaleString("en-IN")}
      </span>
    </nav>
  );
