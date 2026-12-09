import { ReactNode } from "react";

export interface EmptyStateProps {
  /** Text that says what is not here yet. */
  children: ReactNode;
  /** What the user can do next, such as a `Button`. */
  action?: ReactNode;
}

/** Shown in place of a list or section that has nothing in it yet. */
export default function EmptyState({ children, action }: EmptyStateProps) {
  return (
    <div className="margin-bottom-4">
      <p className="margin-top-1">{children}</p>
      {action}
    </div>
  );
}
