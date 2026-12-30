import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { ApiError } from "src/lib/apiError";
import { type State, loadStates, nameOfState } from "src/lib/application";

/** What a page about one item, such as an application or a PA's record, shows: the item with the user's state's code and name and every state, or why there is none to show. */
export type ItemFromAddressOutcome<T> =
  | {
      kind: "loaded";
      item: T;
      stateCode: string;
      stateName: string;
      states: State[];
    }
  | { kind: "notFound" }
  | { kind: "failed" };

/**
 * Loads, with `load`, the item whose ID is in the address, for the signed-in user's state.
 * Returns null until the load ends. The ID is the `id` query parameter because the site is built
 * into fixed files, which cannot have a page for each ID in the path. `load` must be the same
 * function on every render. The item is loaded again whenever `reloadCount` changes, for a page
 * that has just changed it. The item already shown stays on screen during that load, so what the
 * reader has entered under it is not lost.
 */
export function useItemFromAddress<T>(
  load: (stateCode: string, id: string) => Promise<T>,
  reloadCount = 0,
): ItemFromAddressOutcome<T> | null {
  const { user } = useCurrentUser();
  const id = useSearchParams().get("id");
  const [outcome, setOutcome] = useState<ItemFromAddressOutcome<T> | null>(
    null,
  );
  const stateCode = user?.state_code;
  const shownStateAndId = useRef<string | null>(null);

  useEffect(() => {
    const stateAndId = `${stateCode} ${id}`;
    if (shownStateAndId.current !== stateAndId) setOutcome(null);
    shownStateAndId.current = stateAndId;
    if (!stateCode || !id) {
      if (user) setOutcome({ kind: "notFound" });
      return undefined;
    }
    // A load for an item the user has since left must not overwrite the newer one.
    let isLatestRequest = true;
    Promise.all([load(stateCode, id), loadStates()])
      .then(([item, states]) => {
        const stateName = nameOfState(states, stateCode);
        if (isLatestRequest)
          setOutcome({ kind: "loaded", item, stateCode, stateName, states });
      })
      .catch((error: unknown) => {
        const notFound =
          error instanceof ApiError && error.code === "NOT_FOUND";
        if (isLatestRequest)
          setOutcome({ kind: notFound ? "notFound" : "failed" });
      });
    return () => {
      isLatestRequest = false;
    };
  }, [user, stateCode, id, load, reloadCount]);

  return outcome;
}
