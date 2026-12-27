import React from "react";
import { KeepsCurrency } from "../components/money/CurrencySwitch";
import { Button } from "../components/ui";
import { useScreenVersion, type VersionedPage } from "./screens";

/**
 * Our screen or upstream's, with the switch between them. Upstream's screen doesn't know about the
 * currency switch, so it stays in rupees, and `Notes` says what our server counts differently.
 */
export function versioned<Shared extends object, Ours extends Shared>(
  page: VersionedPage,
  New: React.ComponentType<Ours>,
  Original: React.ComponentType<Shared>,
  Notes?: React.ComponentType<Ours>
): React.FC<Ours> {
  return function VersionedScreen(props) {
    const { version, switchLabel, switchScreen } = useScreenVersion(page);
    return (
      <>
        <div className="-mt-2 mb-1 flex justify-end">
          <Button variant="link" size="sm" onClick={switchScreen}>
            {switchLabel}
          </Button>
        </div>
        {version === "new" ? (
          <New {...props} />
        ) : (
          <KeepsCurrency note="The original screen shows amounts in rupees.">
            {Notes && <Notes {...props} />}
            <Original {...props} />
          </KeepsCurrency>
        )}
      </>
    );
  };
}
