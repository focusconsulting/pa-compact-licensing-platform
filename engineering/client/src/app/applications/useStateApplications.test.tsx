import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { CurrentUserContext } from "src/contexts/CurrentUserContext";
import type { ApplicationList } from "src/lib/applicationReview";
import { staffUser } from "src/tests/staff";
import { useStateApplications } from "./useStateApplications";

// The states load at once, so each test decides when the page's load ends by ending the list's.
vi.mock("src/lib/application", () => ({
  loadStates: () => Promise.resolve([]),
  nameOfState: () => "Kansas",
}));

const EMPTY_LIST: ApplicationList = { rows: [], total: 0 };

function asKansasStaff({ children }: { children: ReactNode }) {
  return (
    <CurrentUserContext.Provider value={{ user: staffUser("KS"), error: null }}>
      {children}
    </CurrentUserContext.Provider>
  );
}

/** A list load that stays pending until the test calls `resolve` or `reject`. */
function listLoadTheTestEnds() {
  let resolve!: (list: ApplicationList) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<ApplicationList>((onResolve, onReject) => {
    resolve = onResolve;
    reject = onReject;
  });
  return { load: () => promise, resolve, reject };
}

/** Lets every callback already waiting on a settled promise run. */
const letSettledPromisesRun = () =>
  new Promise((resolve) => {
    setTimeout(resolve);
  });

// The page tests cover a load that ends while the page is open.
describe("loading a state's list of applications for a page", () => {
  it("keeps nothing from a load that ends after the page is left", async () => {
    const pending = listLoadTheTestEnds();
    const { result, unmount } = renderHook(
      () => useStateApplications(pending.load),
      { wrapper: asKansasStaff },
    );

    unmount();
    pending.resolve(EMPTY_LIST);
    await letSettledPromisesRun();

    expect(result.current).toBeNull();
  });

  it("keeps nothing from a load that fails after the page is left", async () => {
    const pending = listLoadTheTestEnds();
    const { result, unmount } = renderHook(
      () => useStateApplications(pending.load),
      { wrapper: asKansasStaff },
    );

    unmount();
    pending.reject(new Error("the API is down"));
    await letSettledPromisesRun();

    expect(result.current).toBeNull();
  });
});
