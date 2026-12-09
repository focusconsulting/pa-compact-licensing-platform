import { Tag } from "@trussworks/react-uswds";
import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";

import "src/styles/status-tag.scss";
import {
  PUBLIC_PILL_BY_STATUS,
  PILL_TONES,
  STATUS_TONES,
  type Pill,
  type StatusByKind,
  type StatusKind,
  type StatusTone,
  type StatusView,
} from "src/lib/status";

export type StatusTagProps = {
  [K in StatusKind]: {
    kind: K;
    status: StatusByKind[K];
    /** Who the tag is shown to. Defaults to `"public"`, so leaving it out never shows the public what only staff should see. */
    view?: StatusView;
  };
}[StatusKind];

// The same two lookups, typed to accept any status for any kind. The props already allow only a
// status that belongs to its kind, but TypeScript no longer knows that once the props are read
// into separate variables.
const TONE_BY_KIND_AND_STATUS = STATUS_TONES as Record<
  StatusKind,
  Record<string, StatusTone>
>;
const PILL_BY_KIND_AND_STATUS = PUBLIC_PILL_BY_STATUS as Record<
  keyof typeof PUBLIC_PILL_BY_STATUS,
  Record<string, Pill>
>;

/**
 * A record's status as a coloured USWDS tag. For a privilege or license, PAs
 * and the public see only Active or Inactive; staff see the status the API
 * computes.
 */
export default function StatusTag({
  kind,
  status,
  view = "public",
}: StatusTagProps) {
  const { t } = useTranslation("status");
  const pill =
    view === "public" && (kind === "privilege" || kind === "license")
      ? PILL_BY_KIND_AND_STATUS[kind][status]
      : null;

  return (
    <Tag
      className={`status-tag--${pill ? PILL_TONES[pill] : TONE_BY_KIND_AND_STATUS[kind][status]}`}
    >
      {pill ? t(`pill.${pill}`) : t(`${kind}.${status}` as ParseKeys<"status">)}
    </Tag>
  );
}
