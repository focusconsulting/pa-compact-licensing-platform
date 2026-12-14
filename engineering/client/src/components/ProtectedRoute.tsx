"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "src/contexts/AuthContext";
import { lastSignInEntry, SIGN_IN_PATHS } from "src/lib/auth";

/** Renders its children only for a signed-in user; anyone else is sent to the sign-in page they last used. */
export default function ProtectedRoute({
  children,
}: {
  children: React.ReactNode;
}) {
  const { isLoading, idToken } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!isLoading && !idToken) {
      router.push(SIGN_IN_PATHS[lastSignInEntry()]);
    }
  }, [isLoading, idToken, router]);

  if (isLoading || !idToken) {
    return null;
  }

  return children;
}
