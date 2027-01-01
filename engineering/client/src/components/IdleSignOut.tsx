"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import IdleWarning from "src/components/IdleWarning";
import { useAuth } from "src/contexts/AuthContext";
import {
  IDLE_LIMIT_MS,
  IDLE_WARNING_MS,
  lastRecordedActivity,
  recordActivity,
} from "src/lib/activity";
import { lastSignInEntry, SIGN_IN_PATHS } from "src/lib/auth";

/** The browser events that count as input from the person. */
const ACTIVITY_EVENTS = ["pointerdown", "keydown", "scroll"] as const;

const MS_PER_SECOND = 1_000;

/** Input is recorded at most once a second, so that scrolling does not write to storage on every event. */
const MIN_MS_BETWEEN_ACTIVITY_RECORDS = MS_PER_SECOND;

/** Idle time is checked once a second, which is how often the warning's countdown changes. */
const IDLE_CHECK_INTERVAL_MS = MS_PER_SECOND;

/**
 * Signs a person out after `IDLE_LIMIT_MS` with no input in any tab, and asks
 * whether they are still there `IDLE_WARNING_MS` before. Idle time is measured
 * against the clock, so a computer that sleeps past the limit is signed out
 * when it wakes. The sign-in page it goes to says why. The API also refuses an
 * idle person's requests, whatever this page does: Cognito's tokens last as long
 * as the limit (`id_token_validity` and `access_token_validity` in
 * `engineering/infrastructure/iac/components/app/opentofu/cognito.tf`, which
 * nothing checks against `IDLE_LIMIT_MS`), and `src/lib/api.ts` does not renew
 * them for an idle person.
 */
export default function IdleSignOut() {
  const { idToken, signOut } = useAuth();
  const router = useRouter();
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null);
  // Input is recorded while signed out too, so typing the password counts, and a person who
  // comes back with a session still stored is measured from their last input, not from now.
  const lastActivityInThisTab = useRef<number | null>(null);
  const isWarning = useRef(false);
  const isSigningOut = useRef(false);

  /** Returns how long before `now` the person last gave input, in this tab or any other. */
  const millisecondsSinceLastActivity = useCallback((now: number) => {
    const lastActivityAt = Math.max(
      lastActivityInThisTab.current ?? 0,
      lastRecordedActivity() ?? 0,
    );
    // No input recorded yet counts as no idle time.
    return now - (lastActivityAt || now);
  }, []);

  /** Records input at `now`, and closes the warning. */
  const markActive = useCallback((now: number) => {
    lastActivityInThisTab.current = now;
    recordActivity(now);
    isWarning.current = false;
    setSecondsLeft(null);
  }, []);

  /** Signs the person out when they have been idle for the limit, or shows the warning with the seconds left when they are close to it. */
  const warnOrSignOutWhenIdle = useCallback(() => {
    if (isSigningOut.current) return;
    const idleMilliseconds = millisecondsSinceLastActivity(Date.now());
    if (idleMilliseconds >= IDLE_LIMIT_MS) {
      isSigningOut.current = true;
      isWarning.current = false;
      setSecondsLeft(null);
      void signOut().then(() =>
        router.push(`${SIGN_IN_PATHS[lastSignInEntry()]}?signedOut=idle`),
      );
    } else if (idleMilliseconds >= IDLE_LIMIT_MS - IDLE_WARNING_MS) {
      isWarning.current = true;
      setSecondsLeft(
        Math.ceil((IDLE_LIMIT_MS - idleMilliseconds) / MS_PER_SECOND),
      );
    }
  }, [millisecondsSinceLastActivity, router, signOut]);

  useEffect(() => {
    const onActivity = () => {
      const now = Date.now();
      if (
        lastActivityInThisTab.current &&
        now - lastActivityInThisTab.current < MIN_MS_BETWEEN_ACTIVITY_RECORDS
      ) {
        return;
      }
      // Input after the limit, such as a key pressed on waking a computer, does not keep a
      // signed-in person signed in; nor does input behind the warning, which asks them to choose.
      if (
        idToken &&
        (isWarning.current ||
          millisecondsSinceLastActivity(now) >= IDLE_LIMIT_MS)
      ) {
        warnOrSignOutWhenIdle();
      } else {
        markActive(now);
      }
    };
    ACTIVITY_EVENTS.forEach((type) =>
      window.addEventListener(type, onActivity, { passive: true }),
    );
    return () =>
      ACTIVITY_EVENTS.forEach((type) =>
        window.removeEventListener(type, onActivity),
      );
  }, [
    warnOrSignOutWhenIdle,
    idToken,
    millisecondsSinceLastActivity,
    markActive,
  ]);

  useEffect(() => {
    if (!idToken) return undefined;
    isSigningOut.current = false;
    warnOrSignOutWhenIdle();
    const timer = setInterval(warnOrSignOutWhenIdle, IDLE_CHECK_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [warnOrSignOutWhenIdle, idToken]);

  if (!idToken) return null;
  return (
    <IdleWarning
      isOpen={secondsLeft !== null}
      secondsLeft={secondsLeft ?? 0}
      onStaySignedIn={() => markActive(Date.now())}
    />
  );
}
