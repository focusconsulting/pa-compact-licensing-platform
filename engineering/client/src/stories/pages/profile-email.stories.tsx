import type { Meta, StoryObj } from "@storybook/nextjs";

import EmailChange from "../../app/profile/email/page";
import { currentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof EmailChange> = {
  title: "App/Profile/Email",
  component: EmailChange,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof EmailChange>;

/** The new address. The "Send code" button emails a code to it and asks for the code. */
export const Default: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": currentUser(),
      "POST /api/me/email-change": {
        new_email: "jordan.new@example.com",
        requested_at: "2026-12-16T15:00:00Z",
      },
    }),
};
