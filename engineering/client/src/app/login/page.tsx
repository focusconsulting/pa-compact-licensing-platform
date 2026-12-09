"use client";

import { Suspense, lazy, useState } from "react";
import { useRouter } from "next/navigation";
import { CognitoUser } from "amazon-cognito-identity-js";
import {
  Alert,
  AlertHeading,
  AlertText,
  Button,
  Form,
  Label,
  TextInput,
} from "@trussworks/react-uswds";
import { useAuth } from "src/contexts/AuthContext";

// The password every user in the local Cognito mock shares. A build for a deployed
// environment leaves it unset, so that build contains neither the list of the mock's users
// to sign in as nor the module that shows it (ADR-0020).
const DEV_PASSWORD = process.env.NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD;
const DevSignIns = process.env.NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD
  ? lazy(() => import("src/components/DevSignIns"))
  : null;

/**
 * The sign-in page. It signs the user in with Cognito. A user an admin created
 * chooses a new password before continuing to the dashboard.
 */
export default function LoginPage() {
  const { signIn, completeNewPassword } = useAuth();
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const [pendingChallenge, setPendingChallenge] = useState<{
    user: CognitoUser;
    userAttributes: Record<string, string>;
  } | null>(null);

  const signInWith = async (emailAddress: string, passwordEntered: string) => {
    setError(null);
    setIsSubmitting(true);
    try {
      const result = await signIn(emailAddress, passwordEntered);
      if (result.type === "newPasswordRequired") {
        setPendingChallenge({
          user: result.user,
          userAttributes: result.userAttributes,
        });
      } else {
        router.push("/dashboard");
      }
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : "Sign in failed");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSignIn = (event: React.FormEvent) => {
    event.preventDefault();
    void signInWith(email, password);
  };

  // Signs in as one of the local Cognito mock's users. It fills in the form as well, so that a
  // failed sign-in leaves what was tried on screen.
  const signInAsMockUser = (mockUserEmail: string) => {
    setEmail(mockUserEmail);
    setPassword(DEV_PASSWORD as string);
    void signInWith(mockUserEmail, DEV_PASSWORD as string);
  };

  async function handleNewPassword(
    event: React.FormEvent,
    newPasswordChallenge: {
      user: CognitoUser;
      userAttributes: Record<string, string>;
    },
  ) {
    event.preventDefault();
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match");
      return;
    }
    setError(null);
    setIsSubmitting(true);
    try {
      await completeNewPassword(
        newPasswordChallenge.user,
        newPassword,
        newPasswordChallenge.userAttributes,
      );
      router.push("/dashboard");
    } catch (caught: unknown) {
      setError(
        caught instanceof Error ? caught.message : "Password change failed",
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  if (pendingChallenge) {
    return (
      <div className="usa-section">
        <div className="grid-container">
          <div className="grid-row">
            <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
              <h1 className="margin-top-0 margin-bottom-2">
                Set a new password
              </h1>
              <p>You must set a new password before continuing.</p>
              {error && (
                <Alert type="error" slim className="margin-bottom-3">
                  <AlertHeading level="h2">Error</AlertHeading>
                  <AlertText>{error}</AlertText>
                </Alert>
              )}
              <Form
                onSubmit={(event) => handleNewPassword(event, pendingChallenge)}
              >
                <Label htmlFor="new-password">New password</Label>
                <TextInput
                  id="new-password"
                  name="new-password"
                  type="password"
                  value={newPassword}
                  onChange={(event) => setNewPassword(event.target.value)}
                  required
                />
                <Label htmlFor="confirm-password">Confirm new password</Label>
                <TextInput
                  id="confirm-password"
                  name="confirm-password"
                  type="password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  required
                />
                <Button
                  type="submit"
                  className="margin-top-3"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? "Saving…" : "Set password"}
                </Button>
              </Form>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 tablet:grid-col-8 desktop:grid-col-6">
            <h1 className="margin-top-0 margin-bottom-3">Sign in</h1>
            {error && (
              <Alert type="error" slim className="margin-bottom-3">
                <AlertHeading level="h2">Error</AlertHeading>
                <AlertText>{error}</AlertText>
              </Alert>
            )}
            <div className="bg-base-lightest padding-3 border border-base-lighter radius-md">
              <Form onSubmit={handleSignIn}>
                <Label htmlFor="email">Email address</Label>
                <TextInput
                  id="email"
                  name="email"
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  required
                />
                <Label htmlFor="password">Password</Label>
                <TextInput
                  id="password"
                  name="password"
                  type="password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
                <Button
                  type="submit"
                  className="margin-top-3"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? "Signing in…" : "Sign in"}
                </Button>
              </Form>
            </div>
            {DevSignIns && (
              <Suspense>
                <DevSignIns onPick={signInAsMockUser} />
              </Suspense>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
