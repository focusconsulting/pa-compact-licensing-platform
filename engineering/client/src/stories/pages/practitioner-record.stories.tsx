import type { Meta, StoryObj } from "@storybook/nextjs";

import PractitionerRecordPage from "../../app/practitioners/record/page";
import { STATES } from "../../tests/applicationData";
import { makePractitionerRecord } from "../../tests/practitionerRecord";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const PRACTITIONER_ID = "5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37";

const meta: Meta<typeof PractitionerRecordPage> = {
  title: "App/Practitioners/Record",
  component: PractitionerRecordPage,
  parameters: {
    layout: "fullscreen",
    nextjs: { navigation: { query: { id: PRACTITIONER_ID } } },
  },
};

export default meta;
type Story = StoryObj<typeof PractitionerRecordPage>;

const record = makePractitionerRecord();

/** An eligible PA who later changed their address, phone, and email, as Kansas staff see the record. */
export const ChangedAfterVerification: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser({
        email: "taylor@sample-state.example",
        given_name: "Taylor",
        role: "state_staff",
        state_code: "KS",
        permissions: ["read_general", "read_private"],
      }),
      "GET /api/public/states": STATES,
      [`GET /api/states/KS/practitioners/${PRACTITIONER_ID}`]: {
        ...record,
        personal: {
          ...record.personal,
          correspondence_email: "jordan.new@sample-pa.example",
          phone: "7855550199",
          residence_line1: "200 Moved Avenue",
          residence_city: "Topeka",
          residence_postal_code: "66603",
          verified: {
            identity: {
              state_code: "KS",
              verified_at: "2026-10-20T17:00:00Z",
              entered_by: "Jordan Sample",
              changed_at: {},
            },
            residence: {
              state_code: "KS",
              verified_at: "2026-10-20T17:00:00Z",
              entered_by: "Jordan Sample",
              changed_at: { address: "2026-11-02T17:00:00Z" },
            },
            contact: {
              state_code: "KS",
              verified_at: "2026-10-20T17:00:00Z",
              entered_by: "Jordan Sample",
              changed_at: {
                phone: "2026-11-03T17:00:00Z",
                email: "2026-11-04T17:00:00Z",
              },
            },
          },
        },
        history: [
          {
            happened_at: "2026-11-04T17:00:00Z",
            kind: "email_changed",
            done_by: "Jordan Sample",
          },
          {
            happened_at: "2026-11-03T17:00:00Z",
            kind: "phone_changed",
            done_by: "Jordan Sample",
          },
          {
            happened_at: "2026-11-02T17:00:00Z",
            kind: "address_changed",
            done_by: "Jordan Sample",
          },
          ...record.history,
        ],
      },
    }),
};
