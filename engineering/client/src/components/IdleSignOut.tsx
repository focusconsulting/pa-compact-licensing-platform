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

const ACTIVITY_EVENTS = ["pointerdown", "keydown", "scroll"] as const;

const RECORD_EVERY_MS = 1_000;

const CHECK_EVERY_MS = 1_000;

/**
 * Signs a person out after `IDLE_LIMIT_MS` with no input in any tab, and asks
 * whether they are still there `IDLE_WARNING_MS` before. Idle time is measured
 * against the clock, so a computer that sleeps past the limit is signed out
 * when it wakes. The sign-in page it goes to says why. Tokens last as long as
 * the limit and are renewed only while the person is active, so the API
 * refuses an idle person's requests whatever this page does.
 */
export default function IdleSignOut() {
  const { idToken, signOut } = useAuth();
  const router = useRouter();
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null);
  // Input is recorded while signed out too, so typing the password counts, and a session
  // restored after a long absence starts from the last input before it.
  const lastActivity = useRef<number | null>(null);
  const isWarning = useRef(false);
  const signingOut = useRef(false);

  const idleMs = useCallback((now: number) => {
    const last = Math.max(
      lastActivity.current ?? 0,
      lastRecordedActivity() ?? 0,
    );
    return now - (last || now);
  }, []);

  const markActive = useCallback((now: number) => {
    lastActivity.current = now;
    recordActivity(now);
    isWarning.current = false;
    setSecondsLeft(null);
  }, []);

  const check = useCallback(() => {
    if (signingOut.current) return;
    const idle = idleMs(Date.now());
    if (idle >= IDLE_LIMIT_MS) {
      signingOut.current = true;
      isWarning.current = false;
      setSecondsLeft(null);
      void signOut().then(() =>
        router.push(`${SIGN_IN_PATHS[lastSignInEntry()]}?signedOut=idle`),
      );
    } else if (idle >= IDLE_LIMIT_MS - IDLE_WARNING_MS) {
      isWarning.current = true;
      setSecondsLeft(Math.ceil((IDLE_LIMIT_MS - idle) / 1_000));
    }
  }, [idleMs, router, signOut]);

  useEffect(() => {
    const onActivity = () => {
      const now = Date.now();
      if (
        lastActivity.current &&
        now - lastActivity.current < RECORD_EVERY_MS
      ) {
        return;
      }
      // Input after the limit, such as a key pressed on waking a computer, does not keep a
      // signed-in person signed in; nor does input behind the warning, which asks them to choose.
      if (idToken && (isWarning.current || idleMs(now) >= IDLE_LIMIT_MS)) {
        check();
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
  }, [check, idToken, idleMs, markActive]);

  useEffect(() => {
    if (!idToken) return undefined;
    signingOut.current = false;
    check();
    const timer = setInterval(check, CHECK_EVERY_MS);
    return () => clearInterval(timer);
  }, [check, idToken]);

  if (!idToken) return null;
  return (
    <IdleWarning
      isOpen={secondsLeft !== null}
      secondsLeft={secondsLeft ?? 0}
      onStaySignedIn={() => markActive(Date.now())}
    />
  );
}
