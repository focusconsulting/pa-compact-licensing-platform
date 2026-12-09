import { ReactNode } from "react";

export interface PageHeadingProps {
  title: ReactNode;
  intro?: ReactNode;
}

/** The page's one `h1`, and the line of text under it when there is one. */
export default function PageHeading({ title, intro }: PageHeadingProps) {
  return (
    <>
      <h1 className="margin-top-0 margin-bottom-2">{title}</h1>
      {intro && <p className="usa-intro margin-top-0">{intro}</p>}
    </>
  );
}
