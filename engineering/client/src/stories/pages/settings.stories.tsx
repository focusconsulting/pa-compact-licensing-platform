import type { Meta, StoryObj } from "@storybook/nextjs";

import Settings from "../../app/settings/page";
import { stateSettings } from "../../tests/settings";
import { currentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof Settings> = {
  title: "App/Settings",
  component: Settings,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof Settings>;

/** ST2: Kansas's administrator, who can change everything but the state's standing. */
export const ForAStateAdministrator: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": currentUser({
        email: "kai.kansas@ks.example",
        given_name: "Kai",
        family_name: "Kansas",
        role: "state_admin",
        state_code: "KS",
        permissions: ["read_general", "admin"],
      }),
      "GET /api/states/KS/settings": stateSettings(),
      "PUT /api/states/KS/settings": stateSettings(),
    }),
};
