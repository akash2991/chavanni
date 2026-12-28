import React from "react";
import { RightPanel } from "../shell/RightPanel";

/** The open request: beside the list, or over it on a narrow screen. */
export const RequestPane: React.FC<{
  overList: boolean;
  open: boolean;
  title: string;
  onClose: () => void;
  onDiscard: () => void;
  footer: React.ReactNode;
  onClick: (e: React.MouseEvent) => void;
  paneRef: React.Ref<HTMLDivElement>;
  children: React.ReactNode;
}> = ({ overList, open, title, onClose, onDiscard, footer, onClick, paneRef, children }) =>
  overList ? (
    <RightPanel
      open={open}
      title={title}
      onClose={onClose}
      onDiscard={onDiscard}
      footer={footer && <div className="space-y-3" onClick={onClick}>{footer}</div>}
    >
      <div ref={paneRef} tabIndex={-1} onClick={onClick} className="rv-pane outline-none">
        {children}
      </div>
    </RightPanel>
  ) : (
    <div ref={paneRef} tabIndex={-1} onClick={onClick} className="rv-pane min-w-0 border-l border-rule pl-6">
      {children}
    </div>
  );
