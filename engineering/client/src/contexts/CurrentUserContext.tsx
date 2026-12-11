"use client";

import React, { createContext, useContext, useEffect, useState } from "react";

import type { components } from "src/api/schema";
import { useAuth } from "src/contexts/AuthContext";
import { api, NotAuthenticatedError } from "src/lib/api";

export type CurrentUser = components["schemas"]["CurrentUser"];

/**
 * Why the signed-in user could not be loaded. `key` names a message under `errors` in
 * `src/i18n/en/dashboard.json`. `detail` is text with no translation: the HTTP status the API
 * answered with, or the browser's own description of a request that failed.
 */
export type CurrentUserError =
  { key: "notAuthenticated" | "load" } | { detail: string };

interface CurrentUserValue {
  user: CurrentUser | null;
  error: CurrentUserError | null;
}

function currentUserErrorFrom(thrown: unknown): CurrentUserError {
  if (thrown instanceof NotAuthenticatedError)
    return { key: "notAuthenticated" };
  if (thrown instanceof Error) return { detail: thrown.message };
  return { key: "load" };
}

/** Exported so that tests and stories can set the signed-in user directly. */
export const CurrentUserContext = createContext<CurrentUserValue>({
  user: null,
  error: null,
});

/** Loads the signed-in user from `/api/me` each time someone signs in, and gives them to every page and the frame around it. */
export function CurrentUserProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const { idToken } = useAuth();
  const [value, setValue] = useState<CurrentUserValue>({
    user: null,
    error: null,
  });

  useEffect(() => {
    setValue({ user: null, error: null });
    if (!idToken) return undefined;
    let isLatestRequest = true;
    api
      .GET("/api/me")
      .then(({ data, response }) => {
        if (!data) throw new Error(`${response.status}`);
        if (isLatestRequest) setValue({ user: data.data, error: null });
      })
      .catch((thrown: unknown) => {
        if (isLatestRequest)
          setValue({ user: null, error: currentUserErrorFrom(thrown) });
      });
    return () => {
      isLatestRequest = false;
    };
  }, [idToken]);

  return (
    <CurrentUserContext.Provider value={value}>
      {children}
    </CurrentUserContext.Provider>
  );
}

/** Returns the signed-in user, or the error from loading them. Both are null while the user is loading and when no one is signed in. */
export function useCurrentUser(): CurrentUserValue {
  return useContext(CurrentUserContext);
}
