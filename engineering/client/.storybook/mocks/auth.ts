/**
 * @file Replaces `src/lib/auth` in Storybook (see `main.ts`): every story is
 * signed in, so pages render without Cognito. The API calls go to the
 * Prism mock, which accepts any bearer token.
 */
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import type * as auth from "src/lib/auth";

const session = {
  isValid: () => true,
  getIdToken: () => ({
    getJwtToken: () => "storybook-token",
    payload: { email: "pat.morgan@example.com" },
  }),
} as unknown as CognitoUserSession;

export const getCurrentSession: typeof auth.getCurrentSession = () =>
  Promise.resolve(session);

export const signIn: typeof auth.signIn = () =>
  Promise.resolve({ type: "success", session } as const);

export const completeNewPassword: typeof auth.completeNewPassword = () =>
  Promise.resolve({ type: "success", session } as const);

export const verifyTotpSetup: typeof auth.verifyTotpSetup = () =>
  Promise.resolve(session);

export const answerTotp: typeof auth.answerTotp = () =>
  Promise.resolve(session);

export const buildAuthenticatorEnrolmentUri: typeof auth.buildAuthenticatorEnrolmentUri =
  (email, secret) => `otpauth://totp/${email}?secret=${secret}`;

export const isSessionExpired: typeof auth.isSessionExpired = () => false;

export const signOut: typeof auth.signOut = () => Promise.resolve();

export const SIGN_IN_PATHS: typeof auth.SIGN_IN_PATHS = {
  pa: "/pa/login",
  staff: "/login",
};

export const lastSignInEntry: typeof auth.lastSignInEntry = () => "staff";

export const startPasswordReset: typeof auth.startPasswordReset = () =>
  Promise.resolve();

export const confirmPasswordReset: typeof auth.confirmPasswordReset = () =>
  Promise.resolve();

export const cognitoErrorCode: typeof auth.cognitoErrorCode = () => undefined;

export const signUp: typeof auth.signUp = () => Promise.resolve("codeSent");

export const confirmSignUp: typeof auth.confirmSignUp = () => Promise.resolve();

export const resendSignUpCode: typeof auth.resendSignUpCode = () =>
  Promise.resolve();
