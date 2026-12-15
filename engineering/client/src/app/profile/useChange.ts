import { useState } from "react";

import { ApiError } from "src/lib/apiError";

/** Reads a refused API call's error code as the field fix the page shows for it, from `fixesByCode`. */
export const apiErrorFix =
  <Fix extends string>(fixesByCode: Partial<Record<string, Fix>>) =>
  (error: unknown): Fix | undefined =>
    error instanceof ApiError ? fixesByCode[error.code] : undefined;

/**
 * The state of a change page's form: what the person must fix, whether the change failed for a
 * reason they can't fix, and whether it is being sent.
 */
export function useChange<Fix extends string>() {
  const [fix, setFix] = useState<Fix | null>(null);
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState(false);

  /** Sends a change. A refusal `fixFor` names becomes the fix; any other is a failure. */
  const send = (
    action: () => Promise<unknown>,
    fixFor: (error: unknown) => Fix | undefined,
  ) => {
    setFix(null);
    setFailed(false);
    setSaving(true);
    action()
      .catch((error: unknown) => {
        const refusal = fixFor(error);
        if (refusal) setFix(refusal);
        else setFailed(true);
      })
      .finally(() => setSaving(false));
  };

  return {
    fix,
    setFix,
    failure: failed ? ("save" as const) : null,
    saving,
    send,
  };
}
