"use client";

import React, { createContext, useContext, useEffect, useState } from "react";

import type { components } from "src/api/schema";
import { useAuth } from "src/contexts/AuthContext";
import { api } from "src/lib/api";

export type CurrentUser = components["schemas"]["CurrentUser"];

interface CurrentUserValue {
  user: CurrentUser | null;
  error: string | null;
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
      .catch((error: unknown) => {
        if (isLatestRequest)
          setValue({
            user: null,
            error:
              error instanceof Error ? error.message : "Failed to load user",
          });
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
