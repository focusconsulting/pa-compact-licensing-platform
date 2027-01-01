import type { Meta, StoryObj } from "@storybook/nextjs";

import { STATES } from "src/tests/applicationData";
import { makeApplicationCase } from "src/tests/applicationReview";
import { PersonalInformation } from "./CaseSections";

const meta: Meta<typeof PersonalInformation> = {
  title: "App/Applications/Case/Personal information",
  component: PersonalInformation,
  parameters: { layout: "padded" },
};

export default meta;
type Story = StoryObj<typeof PersonalInformation>;

const personal = {
  ...makeApplicationCase().personal,
  phone: "7855550100",
  npi: "1234567893",
};

const verifiedByKansas = {
  state_code: "KS",
  verified_at: "2026-10-20T17:00:00Z",
  entered_by: "Jordan Sample",
  changed_at: {},
};

/** Kansas verified every group, and nothing has changed since. */
export const AllVerified: Story = {
  args: {
    states: STATES,
    personal: {
      ...personal,
      verified: {
        identity: verifiedByKansas,
        residence: verifiedByKansas,
        contact: verifiedByKansas,
        education: verifiedByKansas,
        certification: { ...verifiedByKansas, entered_by: null },
      },
    },
  },
};

/** The PA changed their phone after Kansas verified their contact details. Only the phone row shows the change; the email row still shows as verified. */
export const ChangedAfterVerification: Story = {
  args: {
    states: STATES,
    personal: {
      ...personal,
      phone: "7855550199",
      verified: {
        identity: verifiedByKansas,
        contact: {
          ...verifiedByKansas,
          changed_at: { phone: "2026-11-02T17:00:00Z" },
        },
      },
    },
  },
};

/** No state has verified anything yet, so no row has a line under it. */
export const NotVerified: Story = {
  args: { states: STATES, personal },
};
