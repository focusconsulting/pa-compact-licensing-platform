"use client";

import {
  Button,
  Fieldset,
  Form,
  Radio,
  RequiredMarker,
} from "@trussworks/react-uswds";
import { useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import { TextField } from "src/components/TextField";
import type { Search } from "src/lib/verification";

interface SearchFormValues {
  first_name: string;
  last_name: string;
  privilege_number: string;
}

export interface VerifySearchFormProps {
  /** A search to fill the form in with, such as the one whose results are on the page. */
  search?: Search | null;
  onSearch: (search: Search) => void;
  /** Called when the visitor switches between searching by name and by number, so the page can hide the last search's results. */
  onSwitch?: () => void;
}

/**
 * The public lookup's search form: a first and last name, or a privilege
 * number. It follows wireframe V1 in `engineering/docs/design/wireframe-kit.md`.
 * The browser refuses to submit an empty search or a number in the wrong
 * format; the API decides what matches.
 */
export default function VerifySearchForm({
  search = null,
  onSearch,
  onSwitch,
}: VerifySearchFormProps) {
  const { t } = useTranslation("verify");
  const [byNumber, setByNumber] = useState(
    search !== null && "privilege_number" in search,
  );
  const chooseSearchKind = (searchByNumber: boolean) => {
    setByNumber(searchByNumber);
    onSwitch?.();
  };
  // `shouldUnregister` drops a field from the form when its input is removed, so the fields of
  // the kind of search not chosen are neither required nor submitted.
  const form = useForm<SearchFormValues>({
    shouldUnregister: true,
    defaultValues: { ...search },
  });

  const submit = (values: SearchFormValues) =>
    onSearch(
      byNumber
        ? { privilege_number: values.privilege_number.trim() }
        : {
            first_name: values.first_name.trim(),
            last_name: values.last_name.trim(),
          },
    );

  return (
    <FormProvider {...form}>
      <Form onSubmit={form.handleSubmit(submit)} large>
        <p className="text-base-dark">{t("required")}</p>
        <Fieldset
          className="margin-top-3"
          legend={
            <>
              {t("form.legend")} <RequiredMarker />
            </>
          }
        >
          <Radio
            id="search-by-name"
            name="search-by"
            label={t("form.byName")}
            checked={!byNumber}
            onChange={() => chooseSearchKind(false)}
          />
          <Radio
            id="search-by-number"
            name="search-by"
            label={t("form.byNumber")}
            checked={byNumber}
            onChange={() => chooseSearchKind(true)}
          />
        </Fieldset>
        {byNumber ? (
          <TextField
            id="privilege_number"
            label={t("form.number")}
            hint={t("form.numberHint")}
            pattern="\s*[Pp][Aa]-[A-Za-z]{2}-[0-9]{6,}\s*"
          />
        ) : (
          <>
            <TextField
              id="first_name"
              label={t("form.firstName")}
              hint={t("form.nameHint")}
              pattern=".*\S.*"
              maxLength={100}
            />
            <TextField
              id="last_name"
              label={t("form.lastName")}
              pattern=".*\S.*"
              maxLength={100}
            />
          </>
        )}
        <Button type="submit" className="margin-top-3">
          {t("form.search")}
        </Button>
      </Form>
    </FormProvider>
  );
}
