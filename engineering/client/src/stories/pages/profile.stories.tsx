import type { Meta, StoryObj } from "@storybook/nextjs";

import Profile from "../../app/profile/page";
import {
  STATES,
  makeDashboardWithLicense,
  makeProfile,
  makeVerifiedProfile,
} from "../../tests/applicationData";
import { makeCurrentUser, stubApi } from "../../tests/stubApi";

const meta: Meta<typeof Profile> = {
  title: "App/Profile",
  component: Profile,
  parameters: { layout: "fullscreen" },
};

export default meta;
type Story = StoryObj<typeof Profile>;

/** A PA whose details Kansas verified. Only the email, password, address, and phone have "Change". */
export const VerifiedByTheirState: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser(),
      "GET /api/me/profile": makeVerifiedProfile(),
      "GET /api/me/dashboard": makeDashboardWithLicense(),
      "GET /api/public/states": STATES,
    }),
};

/** A PA who has started an application, so no state has verified their details yet. */
export const NotYetVerified: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser(),
      "GET /api/me/profile": makeProfile({
        date_of_birth: "1988-03-14",
        nccpa_certification_number: "1234567",
      }),
      "GET /api/me/dashboard": makeDashboardWithLicense(null),
      "GET /api/public/states": STATES,
    }),
};

/** Back from changing the address. */
export const AddressSaved: Story = {
  ...VerifiedByTheirState,
  parameters: { nextjs: { navigation: { query: { saved: "address" } } } },
};

/** A state's staff member, who changes only their password here. */
export const Staff: Story = {
  beforeEach: () =>
    stubApi({
      "GET /api/me": makeCurrentUser({
        email: "taylor.sample@samplestate.example",
        given_name: "Taylor",
        family_name: "Sample",
        role: "state_staff",
        state_code: "KS",
        permissions: ["read_general", "write"],
      }),
    }),
};
