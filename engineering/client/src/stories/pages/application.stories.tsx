import type { Meta, StoryObj } from "@storybook/nextjs";

import Application from "../../app/application/page";
import { STATES, makeProfile } from "../../tests/applicationData";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof Application> = {
  title: "App/Application",
  component: Application,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof Application>;

/** A PA about to start. Once started, the state picker offers Kansas and Oklahoma, but not Texas, which isn't live. */
export const Start: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser(),
      "GET /api/me/applications": [],
      "GET /api/me/profile": makeProfile(),
      "GET /api/public/states": STATES,
    }),
};
