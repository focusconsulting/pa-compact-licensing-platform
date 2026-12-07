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

/** ST2: a state's administrator, whose standing only the Commission changes. */
export const ForTheState: Story = {};

/** A live state that can't yet be a state of qualifying license. */
export const NotYetAStateOfQualifyingLicense: Story = {
  args: {
    settings: stateSettings({
      status: standing({
        accepts_sql_applications: false,
        sql_applications_note: "background check not in place",
      }),
    }),
  },
};

/** The Commission edits the state's standing too. */
export const ForTheCommission: Story = {
  args: { commission: true },
};
