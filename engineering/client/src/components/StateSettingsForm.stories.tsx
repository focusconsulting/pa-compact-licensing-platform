import type { Meta, StoryObj } from "@storybook/nextjs";

import { makeStateStatus, makeStateSettings } from "src/tests/settings";
import StateSettingsForm from "./StateSettingsForm";

const meta: Meta<typeof StateSettingsForm> = {
  title: "Components/StateSettingsForm",
  component: StateSettingsForm,
  args: {
    settings: makeStateSettings(),
    onSave: async () => makeStateSettings(),
  },
};

export default meta;
type Story = StoryObj<typeof StateSettingsForm>;

/** A state's administrator, who sees the state's status in the compact but cannot change it. */
export const ForTheState: Story = {};

/** A member that isn't live yet, because it can't yet be a state of qualifying license. */
export const NotYetAStateOfQualifyingLicense: Story = {
  args: {
    settings: makeStateSettings({
      status: makeStateStatus({
        is_live: false,
        can_be_qualifying_license_state: false,
        can_be_qualifying_license_state_note: "background check not in place",
      }),
    }),
  },
};

/** The Commission edits the state's status in the compact too. */
export const ForTheCommission: Story = {
  args: { isCommissionView: true },
};
