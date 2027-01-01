import type { Meta, StoryObj } from "@storybook/nextjs";
import { userEvent, within } from "storybook/test";

import CreateAccountPage from "../../app/pa/create-account/page";

const meta: Meta<typeof CreateAccountPage> = {
  title: "App/Create an account",
  component: CreateAccountPage,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof CreateAccountPage>;

/** The first step: the email address and password. */
export const Details: Story = {};

/** The PA checks the address before the account is created. */
export const CheckEmail: Story = {
  play: async ({ canvasElement }) => {
    const page = within(canvasElement);
    await userEvent.type(
      page.getByRole("textbox", { name: /Email address/ }),
      "pat.morgan@example.com",
    );
    await userEvent.type(page.getByLabelText(/Password/), "Passw0rd-long");
    await userEvent.click(page.getByRole("button", { name: "Continue" }));
  },
};

/** The PA enters the code emailed to the address. An email that already has an account sees the same page, which says how to sign in or reset a password when no code arrives. */
export const ConfirmEmail: Story = {
  play: async (context) => {
    await CheckEmail.play?.(context);
    await userEvent.click(
      within(context.canvasElement).getByRole("button", {
        name: "Create account",
      }),
    );
  },
};
