import React, { useState } from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money } from "../../components/money/Money";
import { Badge, Button, Callout, Card, Field, Input, Select } from "../../components/ui";
import { apiJson } from "../../lib/api";
import { formatDayMonth, todayIst } from "../../lib/istDate";
import { useLoaded } from "../hooks/useLoaded";
import { BANK_ACCOUNTS, CASH_IN_HAND, US_WALLET } from "../lib/assetTypes";
import { useCurrency } from "../lib/currency";
import type { OverviewNavigate } from "../lib/navigate";
import { digitsHidden } from "./bank/bankText";
import { LoadError } from "./LoadError";
import { typedNumber, useSaving } from "./loans/saving";
import { ShortMoney } from "./money/ShortMoney";
import { TypeGain, TypeValue } from "./TypeAmounts";
import { TypeFrame, Waiting } from "./TypeHeader";
import { DataAgeProvider, UpdatedOn } from "./UpdatedOn";

type Cash = components["schemas"]["CashResponse"];
type Part = Cash["parts"][number];
type Item = Part["holdings"][number];

const PARTS = [
  { label: BANK_ACCOUNTS, none: "No bank statement imported yet." },
  { label: US_WALLET, none: "No dollar cash at a US broker." },
  { label: CASH_IN_HAND, none: "None entered yet." },
];

/** Which cash in hand is being entered. Without an asset, it is the one everybody's is saved under. */
interface Entry {
  panId: string;
  instrumentId: number | null;
  name: string | null;
}

const EntryForm: React.FC<{
  entry: Entry;
  people: Cash["people"];
  onSaved: () => Promise<void>;
  onClose: () => void;
}> = ({ entry, people, onSaved, onClose }) => {
  const [panId, setPanId] = useState(entry.panId);
  const [amount, setAmount] = useState("");
  const [day, setDay] = useState(todayIst());
  const { busy, error, save } = useSaving(onClose);
  return (
    <form
      aria-label={entry.name ? `New amount: ${entry.name}` : "Add cash in hand"}
      className="space-y-3 border-t border-rule pt-3"
      onSubmit={(e) => {
        e.preventDefault();
        void save(async () => {
          await apiJson("/api/cash-in-hand", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              pan_id: panId,
              amount: typedNumber(amount),
              day,
              instrument_id: entry.instrumentId,
            }),
          });
          await onSaved();
        });
      }}
    >
      {entry.name && <p className="text-sm font-semibold">{entry.name}</p>}
      <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-2">
        {!entry.name && people.length > 1 && (
          <Field label="Person">
            <Select
              label="Person"
              value={panId}
              disabled={busy}
              onValueChange={setPanId}
              options={people.map((p) => ({ value: p.pan_id, label: p.label }))}
            />
          </Field>
        )}
        <Field label="Cash there is now (₹)">
          <Input
            required
            autoFocus
            autoComplete="off"
            inputMode="decimal"
            value={amount}
            disabled={busy}
            onChange={(e) => setAmount(e.target.value)}
          />
        </Field>
        <Field label="On">
          <Input
            required
            type="date"
            max={todayIst()}
            value={day}
            disabled={busy}
            onChange={(e) => setDay(e.target.value)}
          />
        </Field>
      </div>
      <p className="text-sm text-ink-muted">
        Enter all the cash there is on that day, not what was added. Earlier amounts stay in the records.
      </p>
      {error && <Callout tone="error">{error}</Callout>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" size="sm" disabled={busy}>
          Save
        </Button>
        <Button size="sm" disabled={busy} onClick={onClose}>
          Cancel
        </Button>
      </div>
    </form>
  );
};

const ItemRow: React.FC<{
  item: Item;
  inHand: boolean;
  privacy: boolean;
  onOpen: (instrumentId: number) => void;
  onUpdate: (entry: Entry) => void;
}> = ({ item, inHand, privacy, onOpen, onUpdate }) => {
  const label = digitsHidden(item.label, privacy);
  const id = item.instrument_id ?? null;
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 border-t border-rule pt-2">
      <div className="min-w-0 flex-1">
        {id === null ? (
          label
        ) : (
          <Button
            variant="link"
            size="sm"
            className="h-auto! min-h-7 shrink! whitespace-normal! text-left"
            onClick={() => onOpen(id)}
          >
            <span className="whitespace-normal">{label}</span>
          </Button>
        )}
        {item.bank_account_id != null ? (
          <UpdatedOn
            of="bank_accounts"
            id={item.bank_account_id}
            subject={label}
            fallback={
              item.as_of && (
                <p className="text-xs text-ink-muted">
                  Updated {formatDayMonth(item.as_of)} {item.old && <Badge>Old</Badge>}
                </p>
              )
            }
          />
        ) : (
          item.as_of && <p className="text-xs text-ink-muted">Entered for {formatDayMonth(item.as_of)}</p>
        )}
        {item.note && <p className="text-xs text-warning">{item.note}</p>}
      </div>
      <div className="text-right tabular-nums">
        <TypeValue of={item} privacy={privacy} />
        {item.unrealized_gain !== null && (
          <div className="text-xs">
            <TypeGain of={item} privacy={privacy} />
          </div>
        )}
        {inHand && item.pan_id && (
          <div>
            <Button
              variant="link"
              size="sm"
              aria-label={`Enter a new amount: ${label}`}
              onClick={() => onUpdate({ panId: item.pan_id!, instrumentId: id, name: item.label })}
            >
              New amount
            </Button>
          </div>
        )}
      </div>
    </li>
  );
};

const PartCard: React.FC<{
  label: string;
  part: Part | undefined;
  none: string;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  onUpdate: (entry: Entry) => void;
  children?: React.ReactNode;
}> = ({ label, part, none, privacy, onNavigate, onUpdate, children }) => {
  const view = useCurrency();
  return (
    <Card as="section" aria-label={label} className="space-y-3 p-4 text-sm">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-x-3">
          <h2 className="text-md font-semibold">{label}</h2>
          {label === BANK_ACCOUNTS && (
            <Button variant="link" size="sm" onClick={() => onNavigate("bank")}>
              Open Bank →
            </Button>
          )}
        </div>
        {part ? (
          <>
            <div className="flex flex-wrap items-baseline gap-x-2 text-xl font-semibold tabular-nums">
              <TypeValue of={part} privacy={privacy} />
              {part.share_pct !== null && (
                <span className="text-sm font-normal text-ink-muted">{part.share_pct}%</span>
              )}
            </div>
            {/* The total is in rupees, which dollars alone can't be compared with. */}
            {part.native_market_value != null && part.market_value !== null && view.choice === "original" && (
              <p className="text-ink-muted">
                <Money value={part.market_value} privacy={privacy} keepCurrency />
              </p>
            )}
            {part.quality && <QualityBadge quality={part.quality} subject={label} />}
            {label === US_WALLET && <UpdatedOn of="investment_types" id={label} subject={label} />}
          </>
        ) : (
          <p className="text-ink-muted">{none}</p>
        )}
      </div>
      {part && (
        <ul className="space-y-2">
          {part.holdings.map((item, i) => (
            <ItemRow
              key={i}
              item={item}
              inHand={label === CASH_IN_HAND}
              privacy={privacy}
              onOpen={(instrumentId) => onNavigate("holdings", { instrumentId })}
              onUpdate={onUpdate}
            />
          ))}
        </ul>
      )}
      {children}
    </Card>
  );
};

interface CashViewProps {
  panId: string;
  /** The page's own data: a new one means that the figures may have changed. */
  token: unknown;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  /** Reloads every figure. */
  onChanged: () => Promise<void>;
  /** Between the total and the rest. */
  tabs?: React.ReactNode;
  /** Another tab's content, in place of the accounts. */
  children?: React.ReactNode;
}

const CashOf: React.FC<CashViewProps> = ({ panId, token, privacy, onNavigate, onChanged, tabs, children }) => {
  const { data, failed, retry } = useLoaded<Cash>(
    `/api/cash${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}`,
    token
  );
  const [entry, setEntry] = useState<Entry | null>(null);
  const partOf = (label: string) => data?.parts.find((p) => p.label === label);
  return (
    <DataAgeProvider panId={panId} bucket="cash" token={token} privacy={privacy}>
      <div className="space-y-4">
        <TypeFrame
          name="Cash"
          label="Total cash"
          figures={[
            {
              name: "Value",
              value: data ? <ShortMoney reach value={data.market_value} privacy={privacy} /> : failed ? "—" : <Waiting />,
              note: data && (
                <>
                  On {formatDayMonth(data.as_of)} <QualityBadge quality={data.quality} subject="total cash" />
                </>
              ),
            },
          ]}
        />
        {tabs}
        {children}
        {!children && failed && <LoadError title="Cash couldn't be loaded" message={failed} onRetry={retry} />}
        {!children && !data && !failed && (
          <p role="status" className="min-h-dvh text-sm text-ink-muted">
            Adding up cash…
          </p>
        )}
        {!children && data && (
        <div className="grid grid-cols-1 items-start gap-3 lg:grid-cols-3">
          {PARTS.map(({ label, none }) => (
            <PartCard
              key={label}
              label={label}
              part={partOf(label)}
              none={none}
              privacy={privacy}
              onNavigate={onNavigate}
              onUpdate={setEntry}
            >
              {label === CASH_IN_HAND &&
                (entry ? (
                  <EntryForm
                    key={`${entry.panId}-${entry.instrumentId}`}
                    entry={{ ...entry, name: entry.name && digitsHidden(entry.name, privacy) }}
                    people={data.people}
                    onSaved={onChanged}
                    onClose={() => setEntry(null)}
                  />
                ) : (
                  data.people.length > 0 && (
                    <Button
                      size="sm"
                      onClick={() => setEntry({ panId: data.people[0].pan_id, instrumentId: null, name: null })}
                    >
                      Add cash in hand
                    </Button>
                  )
                ))}
            </PartCard>
          ))}
        </div>
        )}
      </div>
    </DataAgeProvider>
  );
};

/** The page of Cash: what is in banks, at US brokers and in hand. */
// Another person starts afresh, so that an amount being entered isn't saved for the last one.
const CashView: React.FC<CashViewProps> = (props) => <CashOf key={props.panId} {...props} />;

export default CashView;
