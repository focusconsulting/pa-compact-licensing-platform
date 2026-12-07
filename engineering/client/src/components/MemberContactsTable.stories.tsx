import type { Meta, StoryObj } from "@storybook/nextjs";

import { MEMBERS } from "src/tests/settings";
import MemberContactsTable from "./MemberContactsTable";

const meta: Meta<typeof MemberContactsTable> = {
  title: "Components/MemberContactsTable",
  component: MemberContactsTable,
  args: { members: MEMBERS },
};

export default meta;
type Story = StoryObj<typeof MemberContactsTable>;

/** ST3: a state with a contact, and one with none yet. */
export const Default: Story = {};
