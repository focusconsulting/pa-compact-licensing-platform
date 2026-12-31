import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import {
  type CurrentUser,
  CurrentUserContext,
} from "src/contexts/CurrentUserContext";
import type { ApplicationList } from "src/lib/applicationReview";
import { makeApplicationRow } from "src/tests/applicationReview";
import { makeStaffUser } from "src/tests/staff";
import { useStateApplications } from "./useStateApplications";

// The mocked states load immediately, so the hook finishes loading only when the test resolves the list.
vi.mock("src/lib/application", () => ({
  loadStates: () => Promise.resolve([]),
  nameOfState: (_states: unknown, stateCode: string) =>
    stateCode === "KS" ? "Kansas" : "Nebraska",
}));

const KANSAS_LIST: ApplicationList = { rows: [makeApplicationRow()], total: 1 };
const NEBRASKA_LIST: ApplicationList = { rows: [], total: 0 };

/** Makes a list load for each state that stays pending until the test calls that state's `resolve` or `reject`. */
function makePendingListLoads() {
  const makePendingList = () => {
    let resolve!: (list: ApplicationList) => void;
    let reject!: (reason: Error) => void;
    const promise = new Promise<ApplicationList>((onResolve, onReject) => {
      resolve = onResolve;
      reject = onReject;
    });
    return { promise, resolve, reject };
  };
  const pendingListByState = {
    KS: makePendingList(),
    NE: makePendingList(),
  };
  const load = (stateCode: string) =>
    pendingListByState[stateCode as "KS" | "NE"].promise;
  return { load, ...pendingListByState };
}

/**
 * Runs the hook for Kansas staff with list loads the test ends. `signInAsNebraskaStaff` changes
 * the signed-in user to Nebraska staff, which starts a second load while Kansas's is pending.
 */
function renderHookForKansasStaff() {
  const pendingLists = makePendingListLoads();
  let signedInUser: CurrentUser = makeStaffUser("KS");
  const { result, rerender } = renderHook(
    () => useStateApplications(pendingLists.load),
    {
      wrapper: ({ children }: { children: ReactNode }) => (
        <CurrentUserContext.Provider
          value={{ user: signedInUser, error: null }}
        >
          {children}
        </CurrentUserContext.Provider>
      ),
    },
  );
  const signInAsNebraskaStaff = () => {
    signedInUser = makeStaffUser("NE");
    rerender();
  };
  return { result, pendingLists, signInAsNebraskaStaff };
}

/** Lets every callback already waiting on a settled promise run, and React apply what they set. */
const letSettledPromisesRun = () =>
  act(
    () =>
      new Promise<void>((resolve) => {
        setTimeout(resolve);
      }),
  );

const NEBRASKA_OUTCOME = {
  kind: "loaded",
  list: NEBRASKA_LIST,
  stateName: "Nebraska",
};

// The page tests cover a load that ends while the same user is signed in.
describe("loading a state's list of applications for a page", () => {
  it("keeps the newer user's list when the earlier user's load ends after the newer one", async () => {
    const { result, pendingLists, signInAsNebraskaStaff } =
      renderHookForKansasStaff();
    signInAsNebraskaStaff();
    pendingLists.NE.resolve(NEBRASKA_LIST);
    await waitFor(() => expect(result.current).toEqual(NEBRASKA_OUTCOME));

    pendingLists.KS.resolve(KANSAS_LIST);
    await letSettledPromisesRun();

    expect(result.current).toEqual(NEBRASKA_OUTCOME);
  });

  it("keeps the newer user's list when the earlier user's load fails after the newer one ends", async () => {
    const { result, pendingLists, signInAsNebraskaStaff } =
      renderHookForKansasStaff();
    signInAsNebraskaStaff();
    pendingLists.NE.resolve(NEBRASKA_LIST);
    await waitFor(() => expect(result.current).toEqual(NEBRASKA_OUTCOME));

    pendingLists.KS.reject(new Error("the API is down"));
    await letSettledPromisesRun();

    expect(result.current).toEqual(NEBRASKA_OUTCOME);
  });
});
