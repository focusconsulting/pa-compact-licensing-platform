import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserPool,
  CognitoUserSession,
  IAuthenticationCallback,
} from "amazon-cognito-identity-js";

// Created on first use, not when this module loads: CognitoUserPool reads the browser's
// localStorage, which does not exist while Next.js pre-renders the pages at build time.
let userPool: CognitoUserPool | null = null;

function getUserPool(): CognitoUserPool {
  if (!userPool) {
    userPool = new CognitoUserPool({
      UserPoolId: process.env.NEXT_PUBLIC_COGNITO_USER_POOL_ID!,
      ClientId: process.env.NEXT_PUBLIC_COGNITO_CLIENT_ID!,
      // Unset in AWS, so the library calls Cognito itself. Local development sets it to the local Cognito's address.
      endpoint: process.env.NEXT_PUBLIC_COGNITO_ENDPOINT_URL || undefined,
    });
  }
  return userPool;
}

/** The name an authenticator app shows for the account. */
const TOTP_ISSUER = "PA Compact Data System";

/**
 * How a sign-in step ended: with a session, or with the challenge Cognito asks the user to answer
 * next. TOTP is the time-based one-time password, the six-digit code an authenticator app shows.
 */
export type SignInResult =
  | { type: "success"; session: CognitoUserSession }
  | {
      type: "newPasswordRequired";
      user: CognitoUser;
      userAttributes: Record<string, string>;
    }
  | { type: "totpSetupRequired"; user: CognitoUser; secret: string }
  | { type: "totpRequired"; user: CognitoUser };

/** The callbacks that settle a sign-in step's promise: with the session, with the next challenge, or with the error. */
function challengeCallbacks(
  user: CognitoUser,
  resolve: (result: SignInResult) => void,
  reject: (error: unknown) => void,
): IAuthenticationCallback {
  return {
    onSuccess: (session) => resolve({ type: "success", session }),
    onFailure: reject,
    newPasswordRequired: (userAttributes) => {
      // Cognito refuses a new password sent with attributes the user cannot change, so they are left out.
      const {
        email_verified: readOnlyEmailVerified,
        email: readOnlyEmail,
        ...writable
      } = userAttributes as Record<string, string>;
      resolve({
        type: "newPasswordRequired",
        user,
        userAttributes: writable,
      });
    },
    mfaSetup: () =>
      user.associateSoftwareToken({
        associateSecretCode: (secret) =>
          resolve({ type: "totpSetupRequired", user, secret }),
        onFailure: reject,
      }),
    totpRequired: () => resolve({ type: "totpRequired", user }),
  };
}

/**
 * Signs in with Cognito. The password is proved with the Secure Remote Password
 * protocol, which never sends it. Resolves with the session, or with the
 * challenge to answer next: a new password for a user an admin created,
 * enrolling an authenticator app, or a code from it.
 */
export function signIn(email: string, password: string): Promise<SignInResult> {
  // The staff pool matches usernames case-sensitively, and staff accounts are created with the
  // email in lowercase, so an email typed with capitals would not be found.
  const username = email.toLowerCase();
  return new Promise((resolve, reject) => {
    const user = new CognitoUser({ Username: username, Pool: getUserPool() });
    user.setAuthenticationFlowType("USER_SRP_AUTH");
    const authenticationDetails = new AuthenticationDetails({
      Username: username,
      Password: password,
    });

    user.authenticateUser(
      authenticationDetails,
      challengeCallbacks(user, resolve, reject),
    );
  });
}

/** Answers a new-password challenge. Resolves with the session, or with the next challenge: a user with no authenticator app is asked to enrol one. */
export function completeNewPassword(
  user: CognitoUser,
  newPassword: string,
  userAttributes: Record<string, string>,
): Promise<SignInResult> {
  return new Promise((resolve, reject) => {
    user.completeNewPasswordChallenge(
      newPassword,
      userAttributes,
      challengeCallbacks(user, resolve, reject),
    );
  });
}

/** Finishes enrolling an authenticator app with the first code it shows. Resolves with the session, which completes the sign-in. */
export function verifyTotpSetup(
  user: CognitoUser,
  code: string,
): Promise<CognitoUserSession> {
  return new Promise((resolve, reject) => {
    user.verifySoftwareToken(code, "Authenticator app", {
      onSuccess: resolve,
      onFailure: reject,
    });
  });
}

/** Answers a request for a one-time code with the code the authenticator app shows. Resolves with the session. */
export function answerTotp(
  user: CognitoUser,
  code: string,
): Promise<CognitoUserSession> {
  return new Promise((resolve, reject) => {
    user.sendMFACode(
      code,
      { onSuccess: resolve, onFailure: reject },
      "SOFTWARE_TOKEN_MFA",
    );
  });
}

/** Returns the `otpauth://` address that enrols an authenticator app, as a QR code or a link. `secret` is the key Cognito issued for the user. */
export function totpUri(email: string, secret: string): string {
  const label = encodeURIComponent(`${TOTP_ISSUER}:${email}`);
  const issuer = encodeURIComponent(TOTP_ISSUER);
  return `otpauth://totp/${label}?secret=${secret}&issuer=${issuer}`;
}

/**
 * Returns whether answering a challenge failed because the user took too long.
 * Cognito allows three minutes by default between starting a sign-in and
 * answering its challenges; after that the user must sign in again.
 */
export function isSessionExpired(error: unknown): boolean {
  return (
    error instanceof Error &&
    (error as Error & { code?: string }).code === "NotAuthorizedException"
  );
}

/** Signs the current user out on this device, clearing the stored session. */
export function signOut(): void {
  getUserPool().getCurrentUser()?.signOut();
}

/** Returns the session stored in this browser if it is still valid, refreshing it first when it has expired. Returns null when there is none. */
export function getCurrentSession(): Promise<CognitoUserSession | null> {
  return new Promise((resolve) => {
    const user = getUserPool().getCurrentUser();
    if (!user) {
      resolve(null);
      return;
    }
    user.getSession(
      (error: Error | null, session: CognitoUserSession | null) => {
        if (error || !session?.isValid()) {
          resolve(null);
        } else {
          resolve(session);
        }
      },
    );
  });
}
