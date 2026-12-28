import React from "react";
import { Spinner } from "../../../components/ui";

export const Reading: React.FC = () => (
  <p role="status" className="flex items-center gap-2 text-ink-muted">
    <Spinner /> Reading the file…
  </p>
);
