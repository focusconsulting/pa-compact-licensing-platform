"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "src/contexts/AuthContext";
import { isIdle } from "src/lib/activity";
import { lastSignInEntry, SIGN_IN_PATHS } from "src/lib/auth";

/**
 * Renders its children only for a signed-in user; anyone else is sent to the
 * sign-in page they last used. Someone signed out for being idle is sent with
 * `?signedOut=idle`, so the page says why. `IdleSignOut` also sends an idle
 * person to the sign-in page; this one adds the same reason in case it runs first.
 */
export default function ProtectedRoute({
  children,
}: {
  children: React.ReactNode;
}) {
  const { isLoading, idToken } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!isLoading && !idToken) {
      const reason = isIdle(Date.now()) ? "?signedOut=idle" : "";
      router.push(`${SIGN_IN_PATHS[lastSignInEntry()]}${reason}`);
    }
  }, [isLoading, idToken, router]);

  if (isLoading || !idToken) {
    return null;
  }

  return children;
}
