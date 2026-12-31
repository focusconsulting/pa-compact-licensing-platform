/** How long a signed-in person may go without input before they are signed out. */
export const IDLE_LIMIT_MS = 10 * 60_000;

/** How long before the limit a person is asked whether they are still there. */
export const IDLE_WARNING_MS = 30_000;

// The key under which the browser's storage holds the time of the last input. Every tab of the
// site shares that storage, so input in one tab keeps the others signed in too.
const LAST_ACTIVITY_STORAGE_KEY = "pa-compact.lastActivity";

/** Records that the person used the page at `now`, a time in milliseconds since 1970. */
export function recordActivity(now: number): void {
  try {
    localStorage.setItem(LAST_ACTIVITY_STORAGE_KEY, String(now));
  } catch {
    // Storage can be blocked, as in a private window. Each tab then keeps its own time.
  }
}

/** Returns the time, in milliseconds since 1970, at which any tab last recorded input. Returns null when none has or storage is blocked. */
export function lastRecordedActivity(): number | null {
  try {
    const stored = Number(localStorage.getItem(LAST_ACTIVITY_STORAGE_KEY));
    return stored > 0 ? stored : null;
  } catch {
    return null;
  }
}

/**
 * Returns whether, at the time `now`, the person has gone `IDLE_LIMIT_MS` without input in any tab. The API
 * client asks before each request, and does not renew an idle person's session.
 */
export function isIdle(now: number): boolean {
  const lastActivityAt = lastRecordedActivity();
  return lastActivityAt !== null && now - lastActivityAt >= IDLE_LIMIT_MS;
}
