import type { Meta, StoryObj } from "@storybook/nextjs";

import PaDashboard from "../../app/dashboard/PaDashboard";
import PractitionerRecordPage from "../../app/practitioners/record/page";
import RescindEligibilityPage from "../../app/practitioners/record/rescind/page";
import type { PractitionerRecord } from "../../lib/practitionerRecord";
import { leaveRescissionNotice } from "../../lib/rescissionNotice";
import { STATES } from "../../tests/applicationData";
import {
  makePractitionerRecord,
  makeRecordApplication,
  rescindedRecord,
} from "../../tests/practitionerRecord";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const ELIGIBLE_RECORD = makePractitionerRecord({
  application: makeRecordApplication({ may_withdraw_eligibility: true }),
});

/** Answers a page's calls with `record`, for Taylor Sample, who works for `stateCode`. */
const stubApiWithRecord = (record: PractitionerRecord, stateCode = "KS") =>
  stubApi({
    "GET /api/me": makeCurrentUser({
      email: "taylor.sample@state.example",
      given_name: "Taylor",
      role: "state_staff",
      state_code: stateCode,
      permissions: ["read_general", "read_private", "write"],
    }),
    "GET /api/public/states": STATES,
    [`GET /api/states/${stateCode}/practitioners/${record.id}`]: record,
  });

const meta: Meta = {
  title: "App/Rescind eligibility",
  parameters: {
    layout: "fullscreen",
    nextjs: { navigation: { query: { id: ELIGIBLE_RECORD.id } } },
  },
};

export default meta;
type Story = StoryObj;

/** An eligible PA's record, seen by staff who may rescind their eligibility. */
export const EligibleRecord: Story = {
  render: () => <PractitionerRecordPage />,
  beforeEach: () => stubApiWithRecord(ELIGIBLE_RECORD),
};

/** The question, with the form for the reason. */
export const Confirm: Story = {
  render: () => <RescindEligibilityPage />,
  beforeEach: () => stubApiWithRecord(ELIGIBLE_RECORD),
};

/** The record just after staff rescinded the eligibility of a PA who held two privileges. */
export const RecordAfterRescinding: Story = {
  render: () => <PractitionerRecordPage />,
  beforeEach: () => {
    leaveRescissionNotice({
      practitionerId: ELIGIBLE_RECORD.id,
      privilegeStateCodes: ["OK", "TX"],
    });
    return stubApiWithRecord(rescindedRecord());
  },
};

/** The same record as staff of another state see it: without the reason. */
export const RecordSeenByAnotherState: Story = {
  render: () => <PractitionerRecordPage />,
  beforeEach: () =>
    stubApiWithRecord(
      rescindedRecord({ eligibility_withdrawal_reason: null }),
      "OK",
    ),
};

/** The dashboard of a PA whose eligibility was rescinded. */
export const PaDashboardAfterRescission: Story = {
  render: () => <PaDashboard />,
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser(),
      "GET /api/public/states": STATES,
      "GET /api/me/dashboard": {
        qualifying_license: null,
        applications: [
          {
            id: "3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36",
            kind: "initial",
            status: "eligibility_withdrawn",
            qualifying_license_state_code: "KS",
            claimed_license_number: "PA-000123",
            opened_at: "2026-10-14T17:00:00Z",
            decided_at: "2026-10-20T17:00:00Z",
            withdrawn_at: null,
            eligibility_withdrawn_at: "2026-11-02T17:00:00Z",
            denial_reason: null,
            denial_reason_detail: null,
            resubmit_by: null,
            timeline: [
              {
                kind: "applied",
                status: "submitted",
                happened_at: "2026-10-14T17:00:00Z",
              },
              {
                kind: "eligible",
                status: "eligible",
                happened_at: "2026-10-20T17:00:00Z",
              },
              {
                kind: "eligibility_withdrawn",
                status: "eligibility_withdrawn",
                happened_at: "2026-11-02T17:00:00Z",
              },
            ],
          },
        ],
        privileges: [],
        primary_action: {
          kind: "apply_for_participation",
          available: true,
          reasons: [],
        },
      },
    }),
};
