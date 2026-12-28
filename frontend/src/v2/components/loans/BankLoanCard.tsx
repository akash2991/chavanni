import React from "react";
import type { components } from "../../../api/schema";
import { InfoTip } from "../../../components/common/InfoTip";
import { Money } from "../../../components/money/Money";
import { formatDayMonth } from "../../../lib/istDate";
import { FigureCard } from "../FigureCard";
import { count, payeeText } from "../bank/bankText";
import { PaidBar } from "./PaidBar";

/** A loan that only the bank payments show. */
export const BankLoanCard: React.FC<{ loan: components["schemas"]["BankLoanDto"]; privacy: boolean }> = ({
  loan, privacy,
}) => {
  const name = loan.name ? payeeText(loan.name, privacy) : "Lender not named by the bank";
  return (
    <FigureCard
      label={name}
      title={<span className="text-ink">{name}</span>}
      className="h-full"
      tip={
        !loan.settled && (
          <InfoTip
            label="Why what is owed isn't known"
            ariaLabel={`${name}: why what is owed isn't known`}
            explanation="No loan statement says what is still owed. Add the loan and link these payments to it."
          />
        )
      }
      action={loan.settled && <span className="text-sm font-semibold text-gain">Paid back</span>}
    >
      <div className="space-y-2 text-sm">
        <p className="text-ink-muted">
          {loan.owner_label} · {formatDayMonth(loan.first_day)} to {formatDayMonth(loan.last_day)}
        </p>
        <PaidBar
          paidName={`Paid back, ${count(loan.count - (loan.borrowed === null ? 0 : 1), "payment")}`}
          paid={loan.repaid}
          left={loan.settled ? "0.00" : null}
          pct={loan.settled ? "100" : null}
          privacy={privacy}
        />
        <p className="text-ink-muted">
          Borrowed <Money value={loan.borrowed} privacy={privacy} />
        </p>
      </div>
    </FigureCard>
  );
};
