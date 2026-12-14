import type { Meta, StoryObj } from "@storybook/nextjs";

import { standing, stateSettings } from "src/tests/settings";
import StateSettingsForm from "./StateSettingsForm";

const meta: Meta<typeof StateSettingsForm> = {
  title: "Components/StateSettingsForm",
  component: StateSettingsForm,
  args: {
    settings: stateSettings(),
    onSave: async () => stateSettings(),
  },
};

export default meta;
type Story = StoryObj<typeof StateSettingsForm>;

/** A state's administrator, whose standing only the Commission changes. */
export const ForTheState: Story = {};

/** A member that isn't live yet, because it can't yet be a state of qualifying license. */
export const NotYetAStateOfQualifyingLicense: Story = {
  args: {
    settings: stateSettings({
      status: standing({
        is_live: false,
        can_be_sql: false,
        can_be_sql_note: "background check not in place",
      }),
    }),
  },
};

/** The Commission edits the state's standing too. */
export const ForTheCommission: Story = {
  args: { commission: true },
};
