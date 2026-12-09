import { ReactNode } from "react";
import {
  Alert,
  AlertHeading,
  AlertText,
  type HeadingLevel,
} from "@trussworks/react-uswds";

export interface AlertBannerProps {
  type: "success" | "info" | "warning" | "error" | "emergency";
  heading?: ReactNode;
  /** Defaults to `h2`. Choose the level that fits the headings around the banner. */
  headingLevel?: HeadingLevel;
  /** A smaller banner, for one line of text with no heading. */
  slim?: boolean;
  children?: ReactNode;
}

/**
 * A page-level message, such as the result of an action. Errors are announced
 * at once (`role="alert"`); any other message is announced once the screen reader
 * finishes what it is reading (`role="status"`).
 */
export default function AlertBanner({
  type,
  heading,
  headingLevel = "h2",
  slim = false,
  children,
}: AlertBannerProps) {
  const urgent = type === "error" || type === "emergency";
  return (
    <Alert
      type={type}
      slim={slim}
      role={urgent ? "alert" : "status"}
      className="margin-bottom-4"
    >
      {heading && <AlertHeading level={headingLevel}>{heading}</AlertHeading>}
      {children && <AlertText>{children}</AlertText>}
    </Alert>
  );
}
