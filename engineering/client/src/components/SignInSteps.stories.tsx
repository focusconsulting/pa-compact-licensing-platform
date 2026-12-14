import type { Meta, StoryObj } from "@storybook/nextjs";
import type { CognitoUser } from "amazon-cognito-identity-js";

import SignInSteps from "./SignInSteps";

const user = {} as CognitoUser;

const meta: Meta<typeof SignInSteps> = {
  title: "Components/SignInSteps",
  component: SignInSteps,
  args: {
    email: "pat.morgan@example.com",
    onChallenge: () => {},
    onSignedIn: () => {},
    onStartOver: () => {},
  },
};

export default meta;
type Story = StoryObj<typeof SignInSteps>;

/** A staff member's first sign-in replaces the temporary password from their invitation. */
export const NewPassword: Story = {
  args: {
    challenge: { type: "newPasswordRequired", user, userAttributes: {} },
  },
};

/** Anyone with no authenticator app sets one up: the QR code, the key, then its first code. */
export const SetUpSignInCode: Story = {
  args: {
    challenge: { type: "totpSetupRequired", user, secret: "JBSWY3DPEHPK3PXP" },
  },
};

/** Every sign-in after that ends with a code from the app. */
export const EnterCode: Story = {
  args: { challenge: { type: "totpRequired", user } },
};
