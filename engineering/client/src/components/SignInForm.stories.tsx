import type { Meta, StoryObj } from "@storybook/nextjs";

import SignInForm from "./SignInForm";

const meta: Meta<typeof SignInForm> = {
  title: "Components/SignInForm",
  component: SignInForm,
  args: { entry: "staff" },
};

export default meta;
type Story = StoryObj<typeof SignInForm>;

/** The staff sign-in page. */
export const Staff: Story = {
  args: {
    children: (
      <p className="margin-top-3">
        <a href="/forgot-password?entry=staff">Forgot password?</a>
      </p>
    ),
  },
};

/** The PA sign-in page, named for PAs. */
export const Pa: Story = {
  args: {
    entry: "pa",
    eyebrow: "PAs",
    children: (
      <p className="margin-top-3">
        <a href="/forgot-password?entry=pa">Forgot password?</a>
      </p>
    ),
  },
};

/** After a password reset, the sign-in page says the password was changed. */
export const AfterPasswordReset: Story = {
  parameters: {
    nextjs: { navigation: { query: { passwordChanged: "1" } } },
  },
};
