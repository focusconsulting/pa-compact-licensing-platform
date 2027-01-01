import { ReactNode } from "react";
import Link, { type LinkProps } from "next/link";
import { useTranslation } from "react-i18next";
import {
  Breadcrumb,
  BreadcrumbBar,
  BreadcrumbLink,
} from "@trussworks/react-uswds";

export interface Crumb {
  label: string;
  /** Left out when there is no page to link to. The label is then shown as plain text. */
  href?: string;
}

export interface CaseLayoutProps {
  /** The pages that lead to this one. The record's name is added as the last breadcrumb. */
  breadcrumbs: Crumb[];
  /** An alert above the title, saying what the reader has just done to the record. */
  notice?: ReactNode;
  /** The page's `h1`: the record's name, or what the page asks about the record. */
  title: string;
  /** The record's name, for the last breadcrumb, when the title is something else. */
  recordName?: string;
  /** A line under the name, such as an application's "Received …". */
  subtitle?: ReactNode;
  /** A summary box or alert banner above the sections. */
  banner?: ReactNode;
  /** The record's `CaseSection`s, in page order. */
  children: ReactNode;
}

/** The page layout for one record, such as an application under review or a PA's record: breadcrumbs, the record's name, then its sections. */
export default function CaseLayout({
  breadcrumbs,
  notice,
  title,
  recordName = title,
  subtitle,
  banner,
  children,
}: CaseLayoutProps) {
  const { t } = useTranslation("common");
  return (
    <>
      <BreadcrumbBar navProps={{ "aria-label": t("breadcrumbs") }}>
        {[
          ...breadcrumbs.map((crumb) => (
            <Breadcrumb key={crumb.label}>
              {crumb.href ? (
                <BreadcrumbLink<LinkProps> asCustom={Link} href={crumb.href}>
                  {crumb.label}
                </BreadcrumbLink>
              ) : (
                crumb.label
              )}
            </Breadcrumb>
          )),
          <Breadcrumb key="current" current>
            {recordName}
          </Breadcrumb>,
        ]}
      </BreadcrumbBar>
      {notice}
      <h1 className="margin-top-0 margin-bottom-1">{title}</h1>
      {subtitle && <p className="margin-top-0 font-body-md">{subtitle}</p>}
      {banner}
      {children}
    </>
  );
}

export interface CaseSectionProps {
  heading: string;
  children: ReactNode;
}

/** One `h2` section of a record. */
export function CaseSection({ heading, children }: CaseSectionProps) {
  return (
    <section className="margin-top-4">
      <h2>{heading}</h2>
      {children}
    </section>
  );
}
