import React, { useEffect, useState } from "react";
import type { components } from "../../../api/schema";
import { Button, Card, Field, Input } from "../../../components/ui";
import { Search } from "../../../components/ui/icons";
import { errorText, postJson, RecordLine } from "../bank/bankShared";
import { digitsHidden, payeeText } from "../bank/bankText";
import type { Decisions } from "../bank/useDecisions";
import { AnswerForm } from "./AnswerForm";

type Found = components["schemas"]["BankFindResponse"];
const MOST = 20;

/** Finds a payment the page missed, to count it and those like it. */
export const AddPayment: React.FC<{ owner: string; privacy: boolean; decisions: Decisions }> = ({
  owner, privacy, decisions,
}) => {
  const [typed, setTyped] = useState("");
  const [found, setFound] = useState<{ text: string; rows: Found["results"] } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const text = typed.trim();
  useEffect(() => {
    setChosen(null);
    setFailed(null);
    if (!text) {
      setFound(null);
      return;
    }
    let current = true;
    const timer = window.setTimeout(() => {
      // In the body, never the URL: a name is personal, and URLs are logged.
      postJson<Found>("/api/bank/find", { text, owner: owner || null, limit: 100 })
        .then((answer) => {
          if (!current) return;
          const out = answer.results.filter((r) => r.transaction && r.direction === "out");
          setFound({ text, rows: out.slice(0, MOST) });
        })
        .catch((err) => current && setFailed(errorText(err)));
    }, 300);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [text, owner]);
  const rows = found?.text === text ? found.rows : null;
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Add one</h2>
      <Card className="space-y-3 p-4">
        <Field label="Find one of its payments" error={failed ?? undefined}>
          <Input
            value={typed}
            maxLength={200}
            autoComplete="off"
            placeholder="A name or an amount"
            icon={<Search />}
            onChange={(e) => setTyped(e.target.value)}
          />
        </Field>
        <div role="status">{rows?.length === 0 && <p className="text-sm text-ink-muted">No payment found.</p>}</div>
        {rows && rows.length > 0 && (
          <ul className="space-y-2 text-sm">
            {rows.map((r) => (
              <li key={r.transaction!.id} className="space-y-2 border-b border-rule pb-2">
                <RecordLine
                  day={r.day}
                  text={payeeText(r.payee, privacy)}
                  detail={`${r.owner_label}, ${digitsHidden(r.account, privacy)}`}
                  amount={r.amount}
                  privacy={privacy}
                />
                {chosen === r.transaction!.id ? (
                  <AnswerForm txnId={chosen} decisions={decisions} onDone={() => setTyped("")} />
                ) : (
                  <Button size="sm" onClick={() => setChosen(r.transaction!.id)}>
                    It repeats
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </section>
  );
};
