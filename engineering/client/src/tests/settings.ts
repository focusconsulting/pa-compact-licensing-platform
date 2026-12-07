import type { MemberContact } from "src/lib/settings";

/** The contacts directory: Kansas has a contact, Oklahoma none yet. */
export const MEMBERS: MemberContact[] = [
  {
    state_code: "KS",
    state_name: "Kansas",
    contact: {
      name: "Kai Kansas",
      email: "kai@ks.example",
      phone: "555-0100",
    },
  },
  { state_code: "OK", state_name: "Oklahoma", contact: null },
];
