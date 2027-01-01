import type { Meta, StoryObj } from "@storybook/nextjs";

import Contacts from "../../app/contacts/page";
import { MEMBER_CONTACTS } from "../../tests/settings";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof Contacts> = {
  title: "App/Contacts",
  component: Contacts,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof Contacts>;

/** Oklahoma's staff see every member state's contact; Oklahoma hasn't added one yet. */
export const ForStateStaff: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser({
        email: "taylor.sample@ok.example",
        given_name: "Taylor",
        role: "state_staff",
        state_code: "OK",
        permissions: ["read_general"],
      }),
      "GET /api/states/OK/member-contacts": MEMBER_CONTACTS,
    }),
};
