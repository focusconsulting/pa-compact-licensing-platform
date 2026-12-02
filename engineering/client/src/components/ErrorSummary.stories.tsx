import type { Meta, StoryObj } from "@storybook/nextjs";

import ErrorSummary from "./ErrorSummary";

const meta: Meta<typeof ErrorSummary> = {
  title: "Components/ErrorSummary",
  component: ErrorSummary,
};

export default meta;
type Story = StoryObj<typeof ErrorSummary>;

/** B2e: step 1 with answers missing. */
export const Step1: Story = {
  args: {
    heading: "Complete these items to continue:",
    items: [
      { id: "residenceLine1", message: "Enter your street address." },
      { id: "licenseNumber", message: "Enter your license number." },
    ],
  },
};

/** B6e: the statements step with nothing agreed. */
export const Statements: Story = {
  args: {
    heading: "Complete these items to submit your application:",
    items: [
      {
        id: "statements",
        message: "Check the boxes to agree to the statements.",
      },
      { id: "swornName", message: "Type your full legal name to sign." },
    ],
  },
};
