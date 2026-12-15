import { ReactNode } from "react";

/** The column the profile pages sit in, for a signed-in user. */
export default function ProfilePageFrame({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-8">{children}</div>
        </div>
      </div>
    </div>
  );
}
