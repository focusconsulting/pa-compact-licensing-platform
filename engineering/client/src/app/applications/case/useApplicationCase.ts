import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { ApiError } from "src/lib/apiError";
import { loadStates, nameOfState } from "src/lib/application";
import {
  type ApplicationCase,
  loadApplicationCase,
} from "src/lib/applicationReview";

/** What a page about one application shows: the application with its state's code and name, or why there is none to show. */
export type CaseOutcome =
  | {
      kind: "loaded";
      application: ApplicationCase;
      stateCode: string;
      stateName: string;
    }
  | { kind: "notFound" }
  | { kind: "failed" };

/**
 * Loads the application named in the address for the signed-in user's state. Returns null until
 * the load ends. The ID is a query parameter because the site is a static export.
 */
export function useApplicationCase(): CaseOutcome | null {
  const { user } = useCurrentUser();
  const applicationId = useSearchParams().get("id");
  const [outcome, setOutcome] = useState<CaseOutcome | null>(null);
  const stateCode = user?.state_code;

  useEffect(() => {
    setOutcome(null);
    if (!stateCode || !applicationId) {
      if (user) setOutcome({ kind: "notFound" });
      return undefined;
    }
    // A load for an application the user has since left must not overwrite the newer one.
    let current = true;
    Promise.all([loadApplicationCase(stateCode, applicationId), loadStates()])
      .then(([application, states]) => {
        const stateName = nameOfState(states, stateCode);
        if (current)
          setOutcome({ kind: "loaded", application, stateCode, stateName });
      })
      .catch((error: unknown) => {
        const notFound =
          error instanceof ApiError && error.code === "NOT_FOUND";
        if (current) setOutcome({ kind: notFound ? "notFound" : "failed" });
      });
    return () => {
      current = false;
    };
  }, [user, stateCode, applicationId]);

  return outcome;
}
