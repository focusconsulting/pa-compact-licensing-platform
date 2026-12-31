import { describe, expect, it } from "vitest";

import { navItemsFor, portalFor, type Permission } from "./navigation";

/** The key of each navigation item a user with `permissions` is shown, in order. */
function getNavItemKeysFor(permissions: Permission[]): string[] {
  return navItemsFor(permissions).map((item) => item.key);
}

// A portal is the set of pages one kind of user sees: PAs, state staff, or the Commission.
describe("the portal a user's permissions give them", () => {
  it.each<[Permission[], string | null]>([
    [["manage_own_record"], "pa"],
    [["read_general", "read_private", "compact_admin"], "commission"],
    [["read_general", "write"], "state"],
    [[], null],
  ])(
    "gives a user with permissions %j the %s portal",
    (permissions, portal) => {
      expect(portalFor(permissions)).toBe(portal);
    },
  );
});

describe("the navigation items a user's permissions give them", () => {
  it("gives a PA the dashboard, the application, and their profile", () => {
    expect(getNavItemKeysFor(["manage_own_record"])).toEqual([
      "dashboard",
      "application",
      "profile",
    ]);
  });

  it("gives state staff who can write every state item, and their profile", () => {
    expect(getNavItemKeysFor(["read_general", "write"])).toEqual([
      "home",
      "applications",
      "upload",
      "uploads",
      "practitioners",
      "contacts",
      "profile",
    ]);
  });

  it("gives a state's administrator its settings", () => {
    expect(getNavItemKeysFor(["read_general", "admin"])).toEqual([
      "home",
      "practitioners",
      "settings",
      "contacts",
      "profile",
    ]);
  });

  it("hides the items that need write from read-only state staff", () => {
    expect(getNavItemKeysFor(["read_general", "read_private"])).toEqual([
      "home",
      "practitioners",
      "contacts",
      "profile",
    ]);
  });

  it("gives the Commission its items", () => {
    expect(
      getNavItemKeysFor(["read_general", "read_private", "compact_admin"]),
    ).toEqual(["home", "practitioners", "settings", "contacts", "profile"]);
  });

  it("gives a user with no permissions no items", () => {
    expect(getNavItemKeysFor([])).toEqual([]);
  });
});
