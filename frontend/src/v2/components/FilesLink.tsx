import React from "react";
import type { FilesTab } from "../lib/filesPage";
import { buttonClass } from "../../components/ui";

/** The one way a page points to where files go in and out. */
export const FilesLink: React.FC<{ tab?: FilesTab; children?: string }> = ({
  tab = "import", children = "Open Import & export",
}) => (
  <a href={`#files?tab=${tab}`} className={buttonClass("link", "sm")}>
    {children} →
  </a>
);
