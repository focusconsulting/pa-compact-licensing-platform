import type { Meta, StoryObj } from "@storybook/nextjs";

import CommissionStateSettings from "../../app/settings/state/page";
import { standing, stateSettings } from "../../tests/settings";
import { currentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof CommissionStateSettings> = {
  title: "App/Settings/State",
  component: CommissionStateSettings,
  parameters: {
    layout: "fullscreen",
    nextjs: { navigation: { query: { code: "NE" } } },
  },
};

export default meta;
type Story = StoryObj<typeof CommissionStateSettings>;

/** A state's settings as the Commission sees it: a member that isn't live yet, so it can't yet be a state of qualifying license. */
export const ForTheCommission: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": currentUser({
        email: "avery.sample@pacompact.example",
        given_name: "Avery",
        role: "compact_admin",
        state_code: null,
        permissions: ["read_general", "read_private", "compact_admin"],
      }),
      "GET /api/commission/states/NE": stateSettings({
        status: standing({
          code: "NE",
          name: "Nebraska",
          member_effective_on: "2026-03-01",
          is_live: false,
          accepts_sql_applications: false,
          sql_applications_note: "background check not in place",
        }),
        privilege_fee_cents: null,
        practice_requirements_url: null,
        applications_emails: [],
        privileges_emails: [],
        discipline_emails: [],
        administrator: null,
      }),
    }),
};
