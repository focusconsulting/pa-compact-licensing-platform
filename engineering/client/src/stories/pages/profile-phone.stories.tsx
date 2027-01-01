import type { Meta, StoryObj } from "@storybook/nextjs";

import PhoneChange from "../../app/profile/phone/page";
import { makeVerifiedProfile } from "../../tests/applicationData";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof PhoneChange> = {
  title: "App/Profile/Phone",
  component: PhoneChange,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof PhoneChange>;

/** The PA's saved phone number, ready to change. */
export const Default: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser(),
      "GET /api/me/profile": makeVerifiedProfile(),
    }),
};
