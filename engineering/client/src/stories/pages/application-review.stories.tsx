import type { Meta, StoryObj } from "@storybook/nextjs";

import ApplicationCasePage from "../../app/applications/case/page";
import WithdrawApplicationPage from "../../app/applications/case/withdraw/page";
import DecidedApplicationsPage from "../../app/applications/decided/page";
import ApplicationsToReviewPage from "../../app/applications/page";
import PractitionerRecordPage from "../../app/practitioners/record/page";
import { storeReviewNoticeForApplicationList } from "../../lib/reviewNotice";
import { STATES } from "../../tests/applicationData";
import {
  INCOMPLETE,
  APPLICATION_ROW_WAITING_ON_THE_PA,
  makeApplicationRow,
  incompleteCase,
  applicationListResponse,
} from "../../tests/applicationReview";
import {
  makePractitionerRecord,
  makeRecordApplication,
} from "../../tests/practitionerRecord";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const APPLICATION_ID = INCOMPLETE.id;
const PRACTITIONER_ID = INCOMPLETE.practitioner_id;

/** Answers a page's calls for Taylor Sample, who works for Kansas, with `routes` for the page's own data. */
const stubApiForKansasStaff = (routes: Record<string, unknown>) =>
  stubApi({
    "GET /api/me": makeCurrentUser({
      email: "taylor.sample@ks.example",
      given_name: "Taylor",
      role: "state_staff",
      state_code: "KS",
      permissions: ["read_general", "read_private", "write"],
    }),
    "GET /api/public/states": STATES,
    ...routes,
  });

const withIdInAddress = (id: string) => ({
  nextjs: { navigation: { query: { id } } },
});

const meta: Meta = {
  title: "App/Application review",
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj;

/** One application whose PA did not answer in time, above one whose PA still has time. */
export const ListWithAnIncompleteApplication: Story = {
  render: () => <ApplicationsToReviewPage />,
  beforeEach: () =>
    stubApiForKansasStaff({
      "GET /api/states/KS/applications": applicationListResponse([
        INCOMPLETE,
        {
          ...APPLICATION_ROW_WAITING_ON_THE_PA,
          id: "11111111-1111-4111-8111-111111111111",
          name: "Riley Sample",
        },
      ]),
    }),
};

/** The list just after staff withdrew an application. */
export const ListAfterWithdrawing: Story = {
  render: () => <ApplicationsToReviewPage />,
  beforeEach: () => {
    storeReviewNoticeForApplicationList({
      kind: "withdrawn",
      name: "Jordan Sample",
      practitionerId: PRACTITIONER_ID,
      answerBy: "2026-12-13",
    });
    return stubApiForKansasStaff({
      "GET /api/states/KS/applications": applicationListResponse([]),
    });
  },
};

/** An incomplete application, seen by staff who may withdraw it. */
export const IncompleteApplication: Story = {
  render: () => <ApplicationCasePage />,
  parameters: withIdInAddress(APPLICATION_ID),
  beforeEach: () =>
    stubApiForKansasStaff({
      [`GET /api/states/KS/applications/${APPLICATION_ID}`]: incompleteCase(),
    }),
};

/** The question before an application is withdrawn. */
export const ConfirmWithdrawal: Story = {
  render: () => <WithdrawApplicationPage />,
  parameters: withIdInAddress(APPLICATION_ID),
  beforeEach: () =>
    stubApiForKansasStaff({
      [`GET /api/states/KS/applications/${APPLICATION_ID}`]: incompleteCase(),
    }),
};

/** A withdrawn application among the decided ones. */
export const DecidedApplications: Story = {
  render: () => <DecidedApplicationsPage />,
  beforeEach: () =>
    stubApiForKansasStaff({
      "GET /api/states/KS/applications/decided": applicationListResponse([
        makeApplicationRow({
          status: "withdrawn",
          withdrawn_at: "2026-12-14T17:00:00Z",
        }),
        makeApplicationRow({
          id: "11111111-1111-4111-8111-111111111111",
          name: "Riley Sample",
          status: "eligible",
          decided_at: "2026-10-20T17:00:00Z",
        }),
      ]),
    }),
};

/** The record of a PA whose application the state withdrew. */
export const RecordWithdrawnByTheState: Story = {
  render: () => <PractitionerRecordPage />,
  parameters: withIdInAddress(PRACTITIONER_ID),
  beforeEach: () =>
    stubApiForKansasStaff({
      [`GET /api/states/KS/practitioners/${PRACTITIONER_ID}`]:
        makePractitionerRecord({
          state_of_qualifying_license: null,
          application: makeRecordApplication({
            status: "withdrawn",
            decided_at: null,
            decided_by: null,
            withdrawn_at: "2026-12-14T17:00:00Z",
            withdrawn_by_state: true,
          }),
          history: [
            {
              happened_at: "2026-12-14T17:00:09Z",
              kind: "email_sent",
              done_by: "PA Compact",
            },
            {
              happened_at: "2026-12-14T17:00:00Z",
              kind: "application_withdrawn_as_incomplete",
              done_by: "Taylor Sample",
            },
            {
              happened_at: "2026-10-19T17:00:00Z",
              kind: "information_requested",
              done_by: "Taylor Sample",
            },
            {
              happened_at: "2026-10-14T17:00:00Z",
              kind: "application_submitted",
              done_by: "Jordan Sample",
            },
          ],
        }),
    }),
};
