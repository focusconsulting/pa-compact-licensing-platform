import type { Meta, StoryObj } from "@storybook/nextjs";

import { makeCompactSettings } from "src/tests/settings";
import StatesTable from "./StatesTable";

const meta: Meta<typeof StatesTable> = {
  title: "Components/StatesTable",
  component: StatesTable,
  args: {
    states: makeCompactSettings().states.filter((state) => state.is_member),
    onMakeLive: () => {},
  },
};

export default meta;
type Story = StoryObj<typeof StatesTable>;

/** A live state, one that is ready to be made live, and one that can't yet be a state of qualifying license. */
export const Default: Story = {};
