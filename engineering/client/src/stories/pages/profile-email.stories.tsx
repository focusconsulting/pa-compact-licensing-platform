import type { Meta, StoryObj } from "@storybook/nextjs";
import { userEvent, within } from "storybook/test";

import EmailChange from "../../app/profile/email/page";
import {
  apiErrorResponse,
  makeCurrentUser,
  stubApi,
} from "../../tests/stubApi";

const meta: Meta<typeof EmailChange> = {
  title: "App/Profile/Email",
  component: EmailChange,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof EmailChange>;

const SEND_CODE = "POST /api/me/email-change";
const CONFIRM_CODE = "POST /api/me/email-change/confirm";

const signedInPaWhoseCodeWasSent = {
  "GET /api/me": makeCurrentUser(),
  [SEND_CODE]: {
    new_email: "jordan.new@example.com",
    requested_at: "2026-12-16T15:00:00Z",
  },
};

/** The new address. The "Send code" button emails a code to it and asks for the code. */
export const Default: Story = {
  beforeEach: () => stubApi(signedInPaWhoseCodeWasSent),
};

/** The PA asks for a code, and the page asks for the code emailed to the new address. */
export const CodeStep: Story = {
  beforeEach: () => stubApi(signedInPaWhoseCodeWasSent),
  play: async ({ canvasElement }) => {
    const page = within(canvasElement);
    await userEvent.type(
      await page.findByRole("textbox", { name: /New email address/ }),
      "jordan.new@example.com",
    );
    await userEvent.click(page.getByRole("button", { name: "Send code" }));
  },
};

async function enterAndConfirmCode(canvasElement: HTMLElement) {
  const page = within(canvasElement);
  await userEvent.type(
    await page.findByRole("textbox", { name: /6-digit code/ }),
    "000000",
  );
  await userEvent.click(page.getByRole("button", { name: "Confirm" }));
}

/** A code that doesn't match the one emailed, or has expired. */
export const WrongCode: Story = {
  beforeEach: () =>
    stubApi({
      ...signedInPaWhoseCodeWasSent,
      [CONFIRM_CODE]: apiErrorResponse("CODE_INVALID", 422),
    }),
  play: async (context) => {
    await CodeStep.play?.(context);
    await enterAndConfirmCode(context.canvasElement);
  },
};

/** A code for a request that is no longer open, because of too many wrong codes or a newer request. */
export const CodeNoLongerWorks: Story = {
  beforeEach: () =>
    stubApi({
      ...signedInPaWhoseCodeWasSent,
      [CONFIRM_CODE]: apiErrorResponse("NOT_FOUND", 404),
    }),
  play: async (context) => {
    await CodeStep.play?.(context);
    await enterAndConfirmCode(context.canvasElement);
  },
};
