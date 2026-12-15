/** How long a signed-in person may go without input before they are signed out. */
export const IDLE_LIMIT_MS = 10 * 60_000;

/** How long before the limit a person is asked whether they are still there. */
export const IDLE_WARNING_MS = 30_000;

// Kept in the browser's storage, which every tab of the site shares, so input in one tab keeps
// the others signed in too.
const LAST_ACTIVITY_KEY = "pa-compact.lastActivity";

/** Records that the person used the page at `now`. */
export function recordActivity(now: number): void {
  try {
    localStorage.setItem(LAST_ACTIVITY_KEY, String(now));
  } catch {
    // Storage can be blocked, as in a private window. Each tab then keeps its own time.
  }
}

/** When any tab last recorded input, or null when none has or storage is blocked. */
export function lastRecordedActivity(): number | null {
  try {
    const stored = Number(localStorage.getItem(LAST_ACTIVITY_KEY));
    return stored > 0 ? stored : null;
  } catch {
    return null;
  }
}

/**
 * Whether the person has gone `IDLE_LIMIT_MS` without input in any tab. The API
 * client asks before each request, and does not renew an idle person's session.
 */
export function isIdle(now: number): boolean {
  const last = lastRecordedActivity();
  return last !== null && now - last >= IDLE_LIMIT_MS;
}
