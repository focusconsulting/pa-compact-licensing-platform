import type { Meta, StoryObj } from "@storybook/nextjs";

import IdleWarning from "./IdleWarning";

const meta: Meta<typeof IdleWarning> = {
  title: "Components/IdleWarning",
  component: IdleWarning,
  parameters: { layout: "fullscreen" },
  args: { isOpen: true, secondsLeft: 30, onStaySignedIn: () => {} },
};

export default meta;
type Story = StoryObj<typeof IdleWarning>;

/** Thirty seconds before a signed-in person who has stopped using the page is signed out. */
export const Open: Story = {};
