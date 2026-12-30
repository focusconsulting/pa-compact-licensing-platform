import type { Meta, StoryObj } from "@storybook/nextjs";

import Settings from "../../app/settings/page";
import { makeCompactSettings, makeStateSettings } from "../../tests/settings";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof Settings> = {
  title: "App/Settings",
  component: Settings,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof Settings>;

/** Kansas's administrator, who can change everything but the state's status in the compact. */
export const ForAStateAdministrator: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser({
        email: "kai.kansas@ks.example",
        given_name: "Kai",
        family_name: "Kansas",
        role: "state_admin",
        state_code: "KS",
        permissions: ["read_general", "admin"],
      }),
      "GET /api/states/KS/settings": makeStateSettings(),
      "PUT /api/states/KS/settings": makeStateSettings(),
    }),
};

const COMMISSION_ADMIN_USER = makeCurrentUser({
  email: "avery.sample@pacompact.example",
  given_name: "Avery",
  role: "compact_admin",
  state_code: null,
  permissions: ["read_general", "read_private", "compact_admin"],
});

/** The Commission's fee, and each member state with what PAs can do there. "Make Nebraska live" opens a confirmation. */
export const ForTheCommission: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": COMMISSION_ADMIN_USER,
      "GET /api/commission/settings": makeCompactSettings(),
      "PUT /api/commission/fee": makeCompactSettings(),
    }),
};
