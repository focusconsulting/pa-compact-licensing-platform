import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserPool,
  CognitoUserSession,
} from "amazon-cognito-identity-js";

// Created on first use, not when this module loads: CognitoUserPool reads the browser's
// localStorage, which does not exist while Next.js pre-renders the pages at build time.
let userPool: CognitoUserPool | null = null;

function getUserPool(): CognitoUserPool {
  if (!userPool) {
    userPool = new CognitoUserPool({
      UserPoolId: process.env.NEXT_PUBLIC_COGNITO_USER_POOL_ID!,
      ClientId: process.env.NEXT_PUBLIC_COGNITO_CLIENT_ID!,
      // Unset in AWS, so the library calls Cognito itself. Local development sets it to the Cognito mock's address.
      endpoint: process.env.NEXT_PUBLIC_COGNITO_ENDPOINT_URL || undefined,
    });
  }
  return userPool;
}

/** How a sign-in step ended: with a session, or with Cognito asking the user to set a new password. */
export type SignInResult =
  | { type: "success"; session: CognitoUserSession }
  | {
      type: "newPasswordRequired";
      user: CognitoUser;
      userAttributes: Record<string, string>;
    };

/**
 * Signs in with Cognito. The password is proved with the Secure Remote Password
 * protocol, which never sends it, unless `NEXT_PUBLIC_COGNITO_AUTH_FLOW` names
 * another flow: the local Cognito mock does not support that protocol
 * (ADR-0010). Resolves with the session, or with a new-password challenge for
 * a user an admin created with a temporary password.
 */
export function signIn(email: string, password: string): Promise<SignInResult> {
  return new Promise((resolve, reject) => {
    const user = new CognitoUser({ Username: email, Pool: getUserPool() });
    user.setAuthenticationFlowType(
      process.env.NEXT_PUBLIC_COGNITO_AUTH_FLOW || "USER_SRP_AUTH",
    );
    const authenticationDetails = new AuthenticationDetails({
      Username: email,
      Password: password,
    });

    user.authenticateUser(authenticationDetails, {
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
    });
  });
}

/** Answers a new-password challenge. Resolves with the signed-in session. */
export function completeNewPassword(
  user: CognitoUser,
  newPassword: string,
  userAttributes: Record<string, string>,
): Promise<CognitoUserSession> {
  return new Promise((resolve, reject) => {
    user.completeNewPasswordChallenge(newPassword, userAttributes, {
      onSuccess: resolve,
      onFailure: reject,
    });
  });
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
