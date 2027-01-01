import { useState } from "react";

import { ApiError } from "src/lib/apiError";

/**
 * Returns a function that takes the error a refused API call raised and returns the problem the
 * page shows for it. `problemsByErrorCode` gives the problem for each API error code; the function
 * returns undefined for any other error.
 */
export const problemFromApiError =
  <Problem extends string>(
    problemsByErrorCode: Partial<Record<string, Problem>>,
  ) =>
  (error: unknown): Problem | undefined =>
    error instanceof ApiError ? problemsByErrorCode[error.code] : undefined;

/**
 * Holds the state of the form on a page that changes one of the person's details. Returns the
 * problem the person must fix (or null), `failure` (`"save"` when the change failed for a reason
 * they can't fix), whether the change is being sent, and the function that sends it.
 */
export function useChangeFormState<Problem extends string>() {
  const [problem, setProblem] = useState<Problem | null>(null);
  const [failed, setFailed] = useState(false);
  const [isSaving, setIsSaving] = useState(false);

  /** Runs `action`, which sends the change. When it is refused, the problem `problemFromError` returns for the error is shown; an error it returns nothing for is a failure. */
  const sendChange = (
    action: () => Promise<unknown>,
    problemFromError: (error: unknown) => Problem | undefined,
  ) => {
    setProblem(null);
    setFailed(false);
    setIsSaving(true);
    action()
      .catch((error: unknown) => {
        const problemFound = problemFromError(error);
        if (problemFound) setProblem(problemFound);
        else setFailed(true);
      })
      .finally(() => setIsSaving(false));
  };

  return {
    problem,
    setProblem,
    failure: failed ? ("save" as const) : null,
    isSaving,
    sendChange,
  };
}
