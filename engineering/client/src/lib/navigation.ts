import type { components } from "src/api/schema";

export type Permission = components["schemas"]["Permission"];

/** The three sets of pages: one for PAs, one for a state's staff, and one for the Commission's staff. */
export type Portal = "pa" | "state" | "commission";

export interface NavItem {
  /** The key of the link's label, under `nav` in `src/i18n/en/shell.json`. */
  key:
    | "dashboard"
    | "application"
    | "home"
    | "applications"
    | "upload"
    | "uploads"
    | "practitioners"
    | "settings"
    | "contacts"
    | "profile";
  href: string;
  /** The permission a user needs to see the link. Hiding the link is a convenience; the API checks the permission on every call. */
  permission?: Permission;
}

/** In the order the header shows them. */
export const NAV_ITEMS_BY_PORTAL: Record<Portal, NavItem[]> = {
  pa: [
    { key: "dashboard", href: "/dashboard" },
    { key: "application", href: "/application" },
    { key: "profile", href: "/profile" },
  ],
  state: [
    { key: "home", href: "/dashboard" },
    { key: "applications", href: "/applications", permission: "write" },
    { key: "upload", href: "/uploads/new", permission: "write" },
    { key: "uploads", href: "/uploads", permission: "write" },
    { key: "practitioners", href: "/practitioners" },
    { key: "settings", href: "/settings", permission: "admin" },
    { key: "contacts", href: "/contacts" },
    { key: "profile", href: "/profile" },
  ],
  commission: [
    { key: "home", href: "/dashboard" },
    { key: "practitioners", href: "/practitioners" },
    { key: "settings", href: "/settings", permission: "compact_admin" },
    { key: "contacts", href: "/contacts" },
    { key: "profile", href: "/profile" },
  ],
};

/** Returns the portal a user sees, or null when they have none. It is chosen by the user's permissions, not their role (`engineering/docs/roles-and-permissions.md`). */
export function portalFor(permissions: Permission[]): Portal | null {
  if (permissions.includes("manage_own_record")) return "pa";
  if (permissions.includes("compact_admin")) return "commission";
  if (permissions.includes("read_general")) return "state";
  return null;
}

/** Returns the navigation links a user with these permissions may see. */
export function navItemsFor(permissions: Permission[]): NavItem[] {
  const portal = portalFor(permissions);
  if (!portal) return [];
  return NAV_ITEMS_BY_PORTAL[portal].filter(
    (item) => !item.permission || permissions.includes(item.permission),
  );
}
