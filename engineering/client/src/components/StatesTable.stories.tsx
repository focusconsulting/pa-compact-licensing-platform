import type { Meta, StoryObj } from "@storybook/nextjs";

import { compactSettings } from "src/tests/settings";
import StatesTable from "./StatesTable";

const meta: Meta<typeof StatesTable> = {
  title: "Components/StatesTable",
  component: StatesTable,
  args: {
    states: compactSettings().states.filter((state) => state.is_member),
    onMakeLive: () => {},
  },
};

export default meta;
type Story = StoryObj<typeof StatesTable>;

/** ST1: live, not yet live, and live but not yet a state of qualifying license. */
export const Default: Story = {};
