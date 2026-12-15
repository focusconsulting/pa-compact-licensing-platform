import type { Meta, StoryObj } from "@storybook/nextjs";

import LicenseComparisonTable from "./LicenseComparisonTable";

const meta: Meta<typeof LicenseComparisonTable> = {
  title: "Components/LicenseComparisonTable",
  component: LicenseComparisonTable,
  args: {
    caption: "The license the PA provided, compared with Kansas' record",
    headers: {
      item: "Item",
      provided: "The PA provided",
      onRecord: "Kansas' record",
      match: "Match",
    },
    matchLabels: { yes: "Yes", no: "No" },
  },
};

export default meta;
type Story = StoryObj<typeof LicenseComparisonTable>;

/** The state's record agrees with what the PA gave. */
export const Matching: Story = {
  args: {
    items: [
      {
        label: "State of Qualifying License number",
        provided: "PA-000123",
        onRecord: "PA-000123",
        matches: true,
      },
      {
        label: "License expiration date",
        provided: "Jun 30, 2027",
        onRecord: "Jun 30, 2027",
        matches: true,
      },
    ],
  },
};

/** The state has no record of the license. */
export const NotFound: Story = {
  args: {
    items: [
      {
        label: "State of Qualifying License number",
        provided: "PA-000123",
        onRecord: "Not found",
        matches: false,
      },
      {
        label: "License expiration date",
        provided: "Jun 30, 2027",
        onRecord: "Not found",
        matches: false,
      },
    ],
  },
};
