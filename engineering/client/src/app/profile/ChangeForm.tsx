import { Button, Form } from "@trussworks/react-uswds";
import Link from "next/link";
import { FormEvent, ReactNode } from "react";
import { FieldValues, FormProvider, UseFormReturn } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import ErrorSummary, { ErrorSummaryItem } from "src/components/ErrorSummary";
import PageHeading from "src/components/PageHeading";

/** Why a change page can't be used or saved: its details didn't load, the API refused the address, or the save failed. */
export type ChangeFailure = "load" | "addressRefused" | "save";

export interface ChangeFormProps<FormValues extends FieldValues> {
  form: UseFormReturn<FormValues>;
  title: string;
  intro?: ReactNode;
  /** The submit button's words, when not "Save". */
  submitLabel?: string;
  /** Links between the submit button and Cancel, such as "Request a new code". */
  afterSubmit?: ReactNode;
  /** What the person must fix before saving, each with the ID of its input. */
  problemsToFix: ErrorSummaryItem[];
  /** Which message to show, a key under `errors` in `src/i18n/en/profile.json`. */
  failure: ChangeFailure | null;
  /** While saving, the fields and Save are disabled so the change can't be sent twice. */
  isSaving: boolean;
  onSave: () => void;
  children: ReactNode;
}

/** A page for changing one of the signed-in person's details: its heading, what to fix, the fields, Save, and Cancel back to the profile. */
export default function ChangeForm<FormValues extends FieldValues>({
  form,
  title,
  intro,
  submitLabel,
  afterSubmit,
  problemsToFix,
  failure,
  isSaving,
  onSave,
  children,
}: ChangeFormProps<FormValues>) {
  const { t } = useTranslation("profile");
  /** Calls `onSave`, and stops the browser sending the form itself, which would reload the page. */
  const saveWithoutReloadingPage = (event: FormEvent) => {
    event.preventDefault();
    onSave();
  };
  return (
    <>
      <PageHeading title={title} intro={intro} />
      {problemsToFix.length > 0 && (
        <ErrorSummary heading={t("fix.heading")} items={problemsToFix} />
      )}
      {failure && (
        <AlertBanner type="error" heading={t("errors.heading")}>
          {t(`errors.${failure}`)}
        </AlertBanner>
      )}
      {failure !== "load" && (
        <FormProvider {...form}>
          <Form onSubmit={saveWithoutReloadingPage} large noValidate>
            <p className="text-base">{t("required")}</p>
            <fieldset disabled={isSaving} className="usa-fieldset">
              {children}
              <Button type="submit" className="margin-top-4">
                {submitLabel ?? t("save")}
              </Button>
              {afterSubmit}
            </fieldset>
            <p className="margin-top-3">
              <Link className="usa-link" href="/profile">
                {t("cancel")}
              </Link>
            </p>
          </Form>
        </FormProvider>
      )}
    </>
  );
}
