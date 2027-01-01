import type { Meta, StoryObj } from "@storybook/nextjs";

import PasswordChange from "../../app/profile/password/page";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof PasswordChange> = {
  title: "App/Profile/Password",
  component: PasswordChange,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof PasswordChange>;

/** The current password and the new one, twice. */
export const Default: Story = {
  beforeEach: () => stubApi({ "GET /api/me": makeCurrentUser() }),
};
