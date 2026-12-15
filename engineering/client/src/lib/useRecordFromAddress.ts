import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { ApiError } from "src/lib/apiError";
import { loadStates, nameOfState } from "src/lib/application";

/** What a page about one record shows: the record with the user's state's code and name, or why there is none to show. */
export type RecordOutcome<T> =
  | { kind: "loaded"; record: T; stateCode: string; stateName: string }
  | { kind: "notFound" }
  | { kind: "failed" };

/**
 * Loads, with `load`, the record whose ID is in the address, for the signed-in user's state.
 * Returns null until the load ends. The ID is the `id` query parameter because the site is a
 * static export. `load` must be the same function on every render.
 */
export function useRecordFromAddress<T>(
  load: (stateCode: string, id: string) => Promise<T>,
): RecordOutcome<T> | null {
  const { user } = useCurrentUser();
  const id = useSearchParams().get("id");
  const [outcome, setOutcome] = useState<RecordOutcome<T> | null>(null);
  const stateCode = user?.state_code;

  useEffect(() => {
    setOutcome(null);
    if (!stateCode || !id) {
      if (user) setOutcome({ kind: "notFound" });
      return undefined;
    }
    // A load for a record the user has since left must not overwrite the newer one.
    let current = true;
    Promise.all([load(stateCode, id), loadStates()])
      .then(([record, states]) => {
        const stateName = nameOfState(states, stateCode);
        if (current)
          setOutcome({ kind: "loaded", record, stateCode, stateName });
      })
      .catch((error: unknown) => {
        const notFound =
          error instanceof ApiError && error.code === "NOT_FOUND";
        if (current) setOutcome({ kind: notFound ? "notFound" : "failed" });
      });
    return () => {
      current = false;
    };
  }, [user, stateCode, id, load]);

  return outcome;
}
