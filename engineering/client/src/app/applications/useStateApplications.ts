import { useEffect, useState } from "react";

import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { loadStates, nameOfState } from "src/lib/application";
import type { ApplicationList } from "src/lib/applicationReview";

/** What a list page shows: nothing yet, the list with the state's name, that the user is not state staff, or that the load failed. */
export type StateApplications =
  | { kind: "loaded"; list: ApplicationList; stateName: string }
  | { kind: "notStateStaff" }
  | { kind: "failed" };

/**
 * Loads one of the signed-in user's state's lists of applications with `load`, and the state's
 * name. Returns null until the load ends. `load` must be the same function on every render.
 */
export function useStateApplications(
  load: (stateCode: string) => Promise<ApplicationList>,
): StateApplications | null {
  const { user } = useCurrentUser();
  const [outcome, setOutcome] = useState<StateApplications | null>(null);
  const stateCode = user?.state_code;

  useEffect(() => {
    setOutcome(null);
    if (!user) return undefined;
    if (!stateCode) {
      setOutcome({ kind: "notStateStaff" });
      return undefined;
    }
    // A load for a user who has since changed must not overwrite the newer one.
    let current = true;
    Promise.all([load(stateCode), loadStates()])
      .then(([list, states]) => {
        const stateName = nameOfState(states, stateCode);
        if (current) setOutcome({ kind: "loaded", list, stateName });
      })
      .catch(() => {
        if (current) setOutcome({ kind: "failed" });
      });
    return () => {
      current = false;
    };
  }, [user, stateCode, load]);

  return outcome;
}
