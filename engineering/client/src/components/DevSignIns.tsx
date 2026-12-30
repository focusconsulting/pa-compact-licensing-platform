"use client";

import {
  Button,
  SummaryBox,
  SummaryBoxContent,
  SummaryBoxHeading,
} from "@trussworks/react-uswds";
import { useEffect, useState } from "react";

import type { SignInEntry } from "src/lib/auth";
import { listMockUsers } from "src/lib/devSignIns";

export interface DevSignInsProps {
  /** Whose pool to list: the PA sign-in page lists PAs, and the staff page staff. */
  entry: SignInEntry;
  onPick: (email: string) => void;
}

/**
 * A list of every user in the local Cognito mock, each a button that signs in
 * as them. It is for local development only: the sign-in page loads this
 * module only in a build that sets the mock's shared password (ADR-0020). Its
 * text is written here, not in the translation files, so that a build for a
 * deployed environment does not contain it.
 */
export default function DevSignIns({ entry, onPick }: DevSignInsProps) {
  const [emails, setEmails] = useState<string[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    listMockUsers(entry)
      .then((found) => {
        if (isLatestRequest) setEmails(found);
      })
      .catch(() => {
        if (isLatestRequest) setFailed(true);
      });
    return () => {
      isLatestRequest = false;
    };
  }, [entry]);

  return (
    <SummaryBox className="margin-top-4">
      <SummaryBoxHeading headingLevel="h2">Seeded users</SummaryBoxHeading>
      <SummaryBoxContent>
        <p>
          Local development only. Choose a user from the local Cognito mock to
          sign in as them.
        </p>
        {failed && <p>The local Cognito mock did not list its users.</p>}
        {emails && (
          <ul className="usa-list usa-list--unstyled">
            {emails.map((email) => (
              <li key={email}>
                <Button type="button" unstyled onClick={() => onPick(email)}>
                  {email}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </SummaryBoxContent>
    </SummaryBox>
  );
}
