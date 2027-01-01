import type { Meta, StoryObj } from "@storybook/nextjs";

import AddressChange from "../../app/profile/address/page";
import { STATES, makeVerifiedProfile } from "../../tests/applicationData";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof AddressChange> = {
  title: "App/Profile/Address",
  component: AddressChange,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof AddressChange>;

/** The PA's saved address, ready to change. */
export const Default: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser(),
      "GET /api/me/profile": makeVerifiedProfile(),
      "GET /api/public/states": STATES,
    }),
};
