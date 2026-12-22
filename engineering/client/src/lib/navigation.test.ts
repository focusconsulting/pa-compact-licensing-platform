import { describe, expect, it } from "vitest";

import { navItemsFor, portalFor, type Permission } from "./navigation";

const navItemKeysFor = (permissions: Permission[]) =>
  navItemsFor(permissions).map((item) => item.key);

describe("portalFor", () => {
  it.each<[Permission[], string | null]>([
    [["manage_own_record"], "pa"],
    [["read_general", "read_private", "compact_admin"], "commission"],
    [["read_general", "write"], "state"],
    [[], null],
  ])("permissions %j give the %s portal", (permissions, portal) => {
    expect(portalFor(permissions)).toBe(portal);
  });
});

describe("navItemsFor", () => {
  it("gives a PA the dashboard, the application, and their profile", () => {
    expect(navItemKeysFor(["manage_own_record"])).toEqual([
      "dashboard",
      "application",
      "profile",
    ]);
  });

  it("gives state staff who can write every state item, and their profile", () => {
    expect(navItemKeysFor(["read_general", "write"])).toEqual([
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
    expect(navItemKeysFor(["read_general", "admin"])).toEqual([
      "home",
      "practitioners",
      "settings",
      "contacts",
      "profile",
    ]);
  });

  it("hides the items that need write from read-only state staff", () => {
    expect(navItemKeysFor(["read_general", "read_private"])).toEqual([
      "home",
      "practitioners",
      "contacts",
      "profile",
    ]);
  });

  it("gives the Commission its items", () => {
    expect(
      navItemKeysFor(["read_general", "read_private", "compact_admin"]),
    ).toEqual(["home", "practitioners", "settings", "contacts", "profile"]);
  });

  it("gives a user with no permissions no items", () => {
    expect(navItemKeysFor([])).toEqual([]);
  });
});
