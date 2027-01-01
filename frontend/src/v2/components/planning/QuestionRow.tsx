import React, { useId, useState } from "react";
import { Badge, Button, type Tone } from "../../../components/ui";
import { ChevronDown, ChevronRight } from "../../../components/ui/icons";
import type { Question, StatusKind } from "../../lib/planning";
import { Part, Words } from "../PlainMarkdown";

const TONE: Record<StatusKind, Tone> = {
  answered: "gain", partly: "highlight", needs: "warning", ca: "accent", adviser: "accent", other: "neutral",
};

/** One question of the plan: its status, short answer and next step, with the rest opened in place. */
export const QuestionRow: React.FC<{ asked: Question }> = ({ asked }) => {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <h3 id={`${id}-q`} className="min-w-0 max-w-4xl text-base font-semibold">{asked.title}</h3>
        <Badge tone={asked.status ? TONE[asked.status.kind] : "neutral"} className="max-w-full whitespace-normal! h-auto! min-h-5">
          <span className="sr-only">Status: </span>
          {asked.status?.text ?? "No status"}
        </Badge>
      </div>
      {asked.short && <p className="mt-1 max-w-4xl text-sm"><Words text={asked.short} /></p>}
      {asked.next && (
        <p className="mt-1 max-w-4xl text-sm text-ink-muted">
          <span className="font-semibold text-ink">Next:</span> <Words text={asked.next} />
        </p>
      )}
      {asked.unknownPlaces.length > 0 && (
        <p className="mt-1 text-xs text-ink-muted">Page: {asked.unknownPlaces.join(", ")}</p>
      )}
      {asked.details.length > 0 && (
        <>
          <Button
            variant="ghost" size="sm" className="mt-1 -ml-2.5" aria-expanded={open} aria-controls={`${id}-d`}
            aria-describedby={`${id}-q`} icon={open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
            onClick={() => setOpen((was) => !was)}
          >
            Details and sources
          </Button>
          <div id={`${id}-d`} hidden={!open} className="mt-1 space-y-2 border-l-2 border-rule pl-3">
            {open && asked.details.map((block, i) => <Part key={i} block={block} />)}
          </div>
        </>
      )}
    </li>
  );
};
