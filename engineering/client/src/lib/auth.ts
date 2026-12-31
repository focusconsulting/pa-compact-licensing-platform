import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserAttribute,
  CognitoUserPool,
  CognitoUserSession,
  IAuthenticationCallback,
} from "amazon-cognito-identity-js";

/**
 * Where a person signs in. PAs and staff sign in on separate Cognito user
 * pools, each from its own sign-in page, and the API accepts a PA-pool account
 * only as a PA.
 */
export type SignInEntry = "pa" | "staff";

/** The pages each entry signs in at. */
export const SIGN_IN_PATHS: Record<SignInEntry, string> = {
  pa: "/pa/login",
  staff: "/login",
};

/**
 * Returns the ID of the Cognito user pool that `entry` signs in on, and of the pool's app client.
 * The variables are named in full, not built from a prefix: Next.js writes each NEXT_PUBLIC_*
 * value into the build only where the code names it.
 */
function userPoolSettingsForEntry(entry: SignInEntry): {
  UserPoolId: string;
  ClientId: string;
} {
  return entry === "pa"
    ? {
        UserPoolId: process.env.NEXT_PUBLIC_COGNITO_PA_USER_POOL_ID!,
        ClientId: process.env.NEXT_PUBLIC_COGNITO_PA_CLIENT_ID!,
      }
    : {
        UserPoolId: process.env.NEXT_PUBLIC_COGNITO_USER_POOL_ID!,
        ClientId: process.env.NEXT_PUBLIC_COGNITO_CLIENT_ID!,
      };
}

const userPools: Partial<Record<SignInEntry, CognitoUserPool>> = {};

/**
 * Returns the Cognito user pool that `entry` signs in on. The pool is created on first use, not
 * when this module loads: CognitoUserPool reads the browser's localStorage, which does not exist
 * while Next.js pre-renders the pages at build time.
 */
function getUserPool(entry: SignInEntry): CognitoUserPool {
  userPools[entry] ??= new CognitoUserPool({
    ...userPoolSettingsForEntry(entry),
    // Unset in AWS, so the library calls Cognito itself. Local development sets it to the local Cognito's address.
    endpoint: process.env.NEXT_PUBLIC_COGNITO_ENDPOINT_URL || undefined,
  });
  return userPools[entry];
}

/** The key under which the browser's storage holds the entry it last signed in at. */
const LAST_SIGN_IN_ENTRY_STORAGE_KEY = "pa-compact.signInEntry";

/** Stores `entry` in the browser, so that a visitor who is signed out is sent back to the page they signed in at. */
function rememberSignInEntry(entry: SignInEntry): void {
  try {
    localStorage.setItem(LAST_SIGN_IN_ENTRY_STORAGE_KEY, entry);
  } catch {
    // Storage can be blocked, as in a private window. The visitor is then sent to the staff page.
  }
}

/** Returns the entry this browser last signed in at, or `staff` when it never has. */
export function lastSignInEntry(): SignInEntry {
  try {
    return localStorage.getItem(LAST_SIGN_IN_ENTRY_STORAGE_KEY) === "pa"
      ? "pa"
      : "staff";
  } catch {
    return "staff";
  }
}

/**
 * Returns the Cognito user signed in on this browser, or null when there is none. Only one pool
 * can hold a session at a time, because signing in at one entry signs the other out.
 */
function getSignedInCognitoUser(): CognitoUser | null {
  return (
    getUserPool("pa").getCurrentUser() ?? getUserPool("staff").getCurrentUser()
  );
}

/**
 * Returns the Cognito user for `email` in the pool that `entry` signs in on, without asking
 * Cognito whether the account exists. The staff pool matches usernames
 * case-sensitively, and staff accounts are created with the email in lowercase, so the email is
 * lowercased: one typed with capitals would not be found.
 */
function getCognitoUserForEmail(
  entry: SignInEntry,
  email: string,
): CognitoUser {
  return new CognitoUser({
    Username: email.toLowerCase(),
    Pool: getUserPool(entry),
  });
}

/** Returns the Cognito error code of a failed call, such as `CodeMismatchException`, or undefined for anything else. */
export function cognitoErrorCode(error: unknown): string | undefined {
  return error instanceof Error
    ? (error as Error & { code?: string }).code
    : undefined;
}

/**
 * The name an authenticator app shows for the account. It is not in a translation file because
 * the app stores it when the person enrols, so it must be the same for everyone.
 */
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

/**
 * Returns the callbacks Cognito calls when a sign-in step for `user` ends. They call `resolve`
 * with the session or with the challenge to answer next, and `reject` with the error.
 */
function buildSignInChallengeCallbacks(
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
 * Signs in with Cognito, on the entry's user pool. The password is proved with
 * the Secure Remote Password protocol, which never sends it. Resolves with the
 * session, or with the challenge to answer next: a new password for a user an
 * admin created, enrolling an authenticator app, or a code from it.
 */
export function signIn(
  entry: SignInEntry,
  email: string,
  password: string,
): Promise<SignInResult> {
  getSignedInCognitoUser()?.signOut();
  rememberSignInEntry(entry);
  return new Promise((resolve, reject) => {
    const user = getCognitoUserForEmail(entry, email);
    user.setAuthenticationFlowType("USER_SRP_AUTH");
    const authenticationDetails = new AuthenticationDetails({
      Username: user.getUsername(),
      Password: password,
    });

    user.authenticateUser(
      authenticationDetails,
      buildSignInChallengeCallbacks(user, resolve, reject),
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
      buildSignInChallengeCallbacks(user, resolve, reject),
    );
  });
}

/** Finishes enrolling an authenticator app with the first code it shows. Resolves with the session, which completes the sign-in. */
export function verifyTotpSetup(
  user: CognitoUser,
  code: string,
): Promise<CognitoUserSession> {
  return new Promise((resolve, reject) => {
    // The second argument is the name Cognito stores for the device. No page shows it.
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
export function buildAuthenticatorEnrolmentUri(
  email: string,
  secret: string,
): string {
  const label = encodeURIComponent(`${TOTP_ISSUER}:${email}`);
  const issuer = encodeURIComponent(TOTP_ISSUER);
  return `otpauth://totp/${label}?secret=${secret}&issuer=${issuer}`;
}

/**
 * Returns whether answering a challenge failed because the user took too long.
 * The user pools allow 15 minutes between starting a sign-in and answering its
 * challenges; after that the user must sign in again. Cognito reports this as
 * `NotAuthorizedException` with a message that starts "Invalid session for the
 * user". It uses the same code with other messages for other refusals, such as
 * "Incorrect username or password.", so the message is checked too.
 */
export function isSessionExpired(error: unknown): boolean {
  return (
    cognitoErrorCode(error) === "NotAuthorizedException" &&
    (error as Error).message.startsWith("Invalid session for the user")
  );
}

/**
 * Asks Cognito to email a code that resets the password. Resolves the same way
 * whether or not the email has an account, so the page cannot say which. Cognito
 * in AWS already answers alike, because both app clients set
 * `prevent_user_existence_errors` in
 * `engineering/infrastructure/iac/components/app/opentofu/cognito.tf`. The
 * local Cognito reports a missing account, which is treated as success.
 */
export function startPasswordReset(
  entry: SignInEntry,
  email: string,
): Promise<void> {
  return new Promise((resolve, reject) => {
    getCognitoUserForEmail(entry, email).forgotPassword({
      onSuccess: () => resolve(),
      onFailure: (error) =>
        cognitoErrorCode(error) === "UserNotFoundException"
          ? resolve()
          : reject(error),
    });
  });
}

/**
 * Sets a new password with the emailed code. An email with no account is
 * refused as a wrong code is, with `CodeMismatchException`.
 */
export function confirmPasswordReset(
  entry: SignInEntry,
  email: string,
  code: string,
  newPassword: string,
): Promise<void> {
  return new Promise((resolve, reject) => {
    getCognitoUserForEmail(entry, email).confirmPassword(code, newPassword, {
      onSuccess: () => resolve(),
      onFailure: (error) =>
        reject(
          cognitoErrorCode(error) === "UserNotFoundException"
            ? Object.assign(new Error(error.message), {
                code: "CodeMismatchException",
              })
            : error,
        ),
    });
  });
}

/** How a sign-up ended: a code was sent to confirm the email, or the environment does not let PAs create accounts. */
export type SignUpResult = "codeSent" | "closed";

/**
 * Creates a PA's account in the PA pool, and Cognito emails a code to confirm
 * the address. When the email already has an account, the code is sent again
 * and the result is the same, so the page cannot say whether the email was
 * registered. That account may already be confirmed, and then no code arrives.
 * Resolves `closed` where only an administrator may create accounts. A
 * password Cognito refuses is raised for the form to show.
 */
export function signUp(email: string, password: string): Promise<SignUpResult> {
  return new Promise((resolve, reject) => {
    getUserPool("pa").signUp(
      email,
      password,
      [new CognitoUserAttribute({ Name: "email", Value: email })],
      [],
      (error) => {
        const code = cognitoErrorCode(error);
        if (!error) {
          resolve("codeSent");
        } else if (code === "UsernameExistsException") {
          getCognitoUserForEmail("pa", email).resendConfirmationCode(() =>
            resolve("codeSent"),
          );
        } else if (code === "NotAuthorizedException") {
          resolve("closed");
        } else {
          reject(error);
        }
      },
    );
  });
}

/**
 * Confirms a new PA's email with the code Cognito sent. Any refusal that is not
 * an expired code or too many tries is reported as a wrong code, so the page
 * says the same for an account that was already confirmed or does not exist.
 */
export function confirmSignUp(email: string, code: string): Promise<void> {
  return new Promise((resolve, reject) => {
    getCognitoUserForEmail("pa", email).confirmRegistration(
      code,
      false,
      (error) => {
        const errorCode = cognitoErrorCode(error);
        if (!error) {
          resolve();
        } else if (
          errorCode === "ExpiredCodeException" ||
          errorCode === "LimitExceededException"
        ) {
          reject(error);
        } else {
          reject(
            Object.assign(new Error(error.message), {
              code: "CodeMismatchException",
            }),
          );
        }
      },
    );
  });
}

/** Asks Cognito to email a new confirmation code. Resolves whatever Cognito answers, so the page cannot say whether the email has an account. */
export function resendSignUpCode(email: string): Promise<void> {
  return new Promise((resolve) => {
    getCognitoUserForEmail("pa", email).resendConfirmationCode(() => resolve());
  });
}

/**
 * Signs the current user out on this device. Cognito is asked to revoke the
 * token that renews the session, so a copy of it stops working too. Resolves
 * once that is done; when it fails, the session stored in this browser is
 * cleared anyway.
 */
export function signOut(): Promise<void> {
  const user = getSignedInCognitoUser();
  if (!user) return Promise.resolve();
  return new Promise((resolve) => {
    user.signOut((error?: unknown) => {
      if (error) user.signOut();
      resolve();
    });
  });
}

/**
 * Changes the signed-in user's password. Cognito answers `NotAuthorizedException` for a wrong
 * current password and `InvalidPasswordException` for a new one that breaks the password rules.
 */
export function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const user = getSignedInCognitoUser();
    if (!user) {
      reject(new Error("Not signed in"));
      return;
    }
    // Cognito changes the password with the session's access token, which getSession loads onto the user.
    user.getSession((sessionError: Error | null) => {
      if (sessionError) {
        reject(sessionError);
        return;
      }
      user.changePassword(currentPassword, newPassword, (error) =>
        error ? reject(error) : resolve(),
      );
    });
  });
}

/** Returns the session stored in this browser if it is still valid, refreshing it first when it has expired. Returns null when there is none. */
export function getCurrentSession(): Promise<CognitoUserSession | null> {
  return new Promise((resolve) => {
    const user = getSignedInCognitoUser();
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
