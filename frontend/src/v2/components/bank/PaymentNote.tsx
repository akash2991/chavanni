import React, { useId, useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Field, Input, Textarea } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { HIDDEN } from "./bankText";
import type { Decisions } from "./useDecisions";

type About = components["schemas"]["PaymentAboutDto"];

interface Props {
  payment: { txnId: number; direction: "in" | "out"; about: About };
  /** Names the payment for screen readers. */
  name: string;
  /** Friends money was lent to before, to choose from. */
  friends: string[];
  privacy: boolean;
  decisions: Decisions;
}

const linkText = (about: About, shownFriend: boolean) =>
  about.note ? "Edit note" : about.asks_friend ? (shownFriend ? "Add a note, or change who it was for" : "Add a note, or say who it was for") : "Add a note";

/** What only the person knows about a payment: a note, and for a loan to a friend, whose it is. */
const NoteForm: React.FC<Props & { onDone?: () => void }> = ({ payment: p, name, friends, decisions, onDone }) => {
  const said = p.about.friend_said ? p.about.friend ?? "" : "";
  const [friend, setFriend] = useState(said);
  const [note, setNote] = useState(p.about.note ?? "");
  const list = useId();
  const changed = friend.trim() !== said || note.trim() !== (p.about.note ?? "");
  return (
    <form
      aria-label={`Note on ${name}`}
      className="w-full max-w-lg space-y-2"
      onSubmit={async (e) => {
        e.preventDefault();
        // The friend is only sent when it was changed: otherwise the bank's own name stays.
        if (await decisions.saveNote({ txn_id: p.txnId, note, friend: friend === said ? null : friend })) onDone?.();
      }}
    >
      {p.about.asks_friend && (
        <Field
          label={p.direction === "out" ? "Lent to" : "Came back for the loan to"}
          description={p.about.friend && !p.about.friend_said ? `The bank says ${p.about.friend}.` : undefined}
        >
          <Input size="sm" maxLength={120} autoComplete="off" list={list} value={friend} onChange={(e) => setFriend(e.target.value)} />
        </Field>
      )}
      <datalist id={list}>{friends.map((n) => <option key={n} value={n} />)}</datalist>
      <Field label="Note" description="Search finds it. The bank's own text stays as it is.">
        <Textarea rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" type="submit" disabled={!changed} loading={decisions.busy}>Save</Button>
        {onDone && <Button size="sm" variant="ghost" onClick={onDone}>Cancel</Button>}
      </div>
    </form>
  );
};

/** What the note says the payment is. Nothing changes until the person takes it. */
const NoteOffer: React.FC<Pick<Props, "payment" | "name" | "decisions"> & { onFiled?: () => void }> = ({ payment, name, decisions, onFiled }) => {
  const offer = payment.about.suggestion;
  return offer && (
    <p>
      Suggestion: <strong>{offer.label}</strong>. <span className="text-ink-muted">{offer.why}</span>{" "}
      <Button
        size="sm" disabled={decisions.busy} aria-label={`Use it: ${offer.label} for ${name}`}
        onClick={async () => {
          if (await decisions.file({ txn_ids: [payment.txnId], category: offer.category, always: false }, offer.label)) onFiled?.();
        }}
      >
        Use it
      </Button>
    </p>
  );
};

interface NoteProps extends Props {
  /** The form is open at once, where the question is who a payment was for. */
  asking?: boolean;
  /** Not where the heading already names the friend. */
  hideFriend?: boolean;
  /** Not where the same suggestion is already made for a whole group. */
  hideOffer?: boolean;
  onFiled?: () => void;
}

/** The note on a payment, written and changed in place, with the category it suggests. */
export const PaymentNote: React.FC<NoteProps> = ({ asking = false, hideFriend = false, hideOffer = false, onFiled, ...props }) => {
  const [editing, setEditing] = useState(false);
  const { payment: { about, direction }, name, privacy } = props;
  if (privacy) {
    if (asking) return <p className="text-sm text-ink-muted">Turn privacy mode off to say who it was for.</p>;
    return about.note ? <p className="text-sm"><span className="text-ink-muted">Note:</span> {HIDDEN}</p> : null;
  }
  if (asking) return <NoteForm {...props} />;
  if (editing) return <NoteForm {...props} onDone={() => setEditing(false)} />;
  return (
    <div className="space-y-1 text-sm">
      {about.friend && !hideFriend && (
        <p>
          <span className="text-ink-muted">{direction === "out" ? "Lent to:" : "For the loan to:"}</span>{" "}
          <strong>{about.friend}</strong>
          {about.friend_said && <span className="text-ink-muted">, you said so</span>}
        </p>
      )}
      {about.note && (
        <p className="break-words whitespace-pre-line [overflow-wrap:anywhere]">
          <span className="text-ink-muted">Note, {formatDayMonth(about.written_on!)}:</span> {about.note}
        </p>
      )}
      <Button size="sm" variant="link" aria-label={`${linkText(about, about.friend !== null)}: ${name}`} onClick={() => setEditing(true)}>
        {linkText(about, about.friend !== null)}
      </Button>
      {!hideOffer && <NoteOffer payment={props.payment} name={name} decisions={props.decisions} onFiled={onFiled} />}
    </div>
  );
};
