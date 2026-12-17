import type { Meta, StoryObj } from "@storybook/nextjs";

import InformationRequestThread from "./InformationRequestThread";

const meta: Meta<typeof InformationRequestThread> = {
  title: "Components/InformationRequestThread",
  component: InformationRequestThread,
  args: { onOpenFile: () => undefined },
};

export default meta;
type Story = StoryObj<typeof InformationRequestThread>;

/** The PA answered and sent a file. */
export const Replied: Story = {
  args: {
    entries: [
      {
        key: "2026-10-19T17:00:00Z",
        askedLine: "You asked on Oct 19, 2026",
        note: "Please send your PA program transcript, so we can confirm you graduated from an accredited program.",
        repliedLine: "Jordan Sample replied on Oct 21, 2026",
        reply: "My transcript is attached.",
        files: [{ id: "1", label: "transcript.pdf (PDF, 180 KB)" }],
      },
    ],
  },
};

/** The PA's time to reply has ended, so the state can withdraw the application. */
export const NotAnsweredInTime: Story = {
  args: {
    entries: [
      {
        key: "2026-10-19T17:00:00Z",
        askedLine: "You asked on Oct 19, 2026",
        note: "Please send your PA program transcript.",
        repliedLine: "Jordan Sample hasn’t replied.",
        files: [],
        nextStep: (
          <>
            <p className="margin-top-0">
              Jordan Sample didn’t send the requested materials by Dec 13, 2026,
              60 days after you received the application. The application is
              incomplete. Withdraw it to close it.
            </p>
            <a className="usa-button" href="#withdraw">
              Withdraw application
            </a>
          </>
        ),
      },
    ],
  },
};

/** The state is still waiting on the PA. */
export const Waiting: Story = {
  args: {
    entries: [
      {
        key: "2026-10-19T17:00:00Z",
        askedLine: "You asked on Oct 19, 2026",
        note: "Please send your PA program transcript.",
        repliedLine: "Jordan Sample has not replied yet.",
        files: [],
      },
    ],
  },
};
