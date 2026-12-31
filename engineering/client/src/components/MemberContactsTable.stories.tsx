import type { Meta, StoryObj } from "@storybook/nextjs";

import { MEMBER_CONTACTS } from "src/tests/settings";
import MemberContactsTable from "./MemberContactsTable";

const meta: Meta<typeof MemberContactsTable> = {
  title: "Components/MemberContactsTable",
  component: MemberContactsTable,
  args: { members: MEMBER_CONTACTS },
};

export default meta;
type Story = StoryObj<typeof MemberContactsTable>;

/** A state with a contact, and one with none yet. */
export const Default: Story = {};
