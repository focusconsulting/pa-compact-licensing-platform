import type { Meta, StoryObj } from "@storybook/nextjs";
import { FormProvider, useForm } from "react-hook-form";

import FeeField from "./FeeField";

const meta: Meta<typeof FeeField> = {
  title: "Components/FeeField",
  component: FeeField,
  args: {
    id: "fee",
    label: "Fee for a Compact Privilege in Sample State",
    hint: "The PA pays this for a Compact Privilege in Sample State.",
  },
  decorators: [
    (Story) => {
      const form = useForm({ defaultValues: { fee: "100.00" } });
      return (
        <FormProvider {...form}>
          <Story />
        </FormProvider>
      );
    },
  ],
};

export default meta;
type Story = StoryObj<typeof FeeField>;

/** The state's fee. */
export const Default: Story = {};

/** An amount that isn't in dollars. */
export const WithError: Story = {
  args: { error: "Enter the fee in dollars, up to 100000.00, such as 100.00." },
};
