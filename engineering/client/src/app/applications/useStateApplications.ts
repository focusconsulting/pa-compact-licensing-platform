import { useEffect, useState } from "react";

import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { loadStates, nameOfState } from "src/lib/application";
import type { ApplicationList } from "src/lib/applicationReview";

/** What a page that lists a state's applications shows: the list with the state's name, that the user is not state staff, or that the load failed. */
export type StateApplicationsOutcome =
  | { kind: "loaded"; list: ApplicationList; stateName: string }
  | { kind: "notStateStaff" }
  | { kind: "failed" };

/**
 * Loads one of the signed-in user's state's lists of applications with `load`, and the state's
 * name. Returns null until the load ends. `load` must be the same function on every render.
 */
export function useStateApplications(
  load: (stateCode: string) => Promise<ApplicationList>,
): StateApplicationsOutcome | null {
  const { user } = useCurrentUser();
  const [outcome, setOutcome] = useState<StateApplicationsOutcome | null>(null);
  const stateCode = user?.state_code;

  useEffect(() => {
    setOutcome(null);
    if (!user) return undefined;
    if (!stateCode) {
      setOutcome({ kind: "notStateStaff" });
      return undefined;
    }
    // A load for a user who has since changed must not overwrite the newer one.
    let isLatestRequest = true;
    Promise.all([load(stateCode), loadStates()])
      .then(([list, states]) => {
        const stateName = nameOfState(states, stateCode);
        if (isLatestRequest) setOutcome({ kind: "loaded", list, stateName });
      })
      .catch(() => {
        if (isLatestRequest) setOutcome({ kind: "failed" });
      });
    return () => {
      isLatestRequest = false;
    };
  }, [user, stateCode, load]);

  return outcome;
}
