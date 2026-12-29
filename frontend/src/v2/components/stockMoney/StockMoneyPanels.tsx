import React from "react";
import { useTheme } from "../../../theme/store";
import { Dividends } from "./Dividends";
import { TradingFees } from "./TradingFees";
import { UsTransfers } from "./UsTransfers";

/** Under the holdings of the US stocks and India stocks filters: money sent, dividends and fees. */
const StockMoneyPanels: React.FC<{
  panId: string;
  bucket: "us_stocks" | "india_stocks";
  refreshToken: unknown;
  privacy: boolean;
}> = ({ bucket, ...page }) => {
  const panel = { ...page, themeKey: useTheme().key };
  return (
    <div className="space-y-6">
      {bucket === "us_stocks" && <UsTransfers {...panel} />}
      <Dividends bucket={bucket} {...panel} />
      <TradingFees bucket={bucket} {...panel} />
    </div>
  );
};

export default StockMoneyPanels;
