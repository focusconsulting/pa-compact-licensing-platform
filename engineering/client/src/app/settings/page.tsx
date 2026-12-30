"use client";

import { Button, Form } from "@trussworks/react-uswds";
import { useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import ErrorSummary from "src/components/ErrorSummary";
import FeeField from "src/components/FeeField";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { SelectField } from "src/components/SelectField";
import StateSettingsForm from "src/components/StateSettingsForm";
import StatesTable from "src/components/StatesTable";
import LoadFailed from "src/app/settings/LoadFailed";
import { useCurrentUser } from "src/contexts/CurrentUserContext";
import { portalFor } from "src/lib/navigation";
import {
  type CompactSettings,
  type StateSettings,
  type StateStatus,
  centsToDollars,
  dollarsToCents,
  loadCompactSettings,
  loadStateSettings,
  makeStateLive,
  saveCompactFee,
  saveStateSettings,
} from "src/lib/settings";

/** The result of what the Commission just did on the page, shown above the forms: the fee was saved, a state was made live (and whether the list could be reloaded to show it), or the change failed. */
type CompactSettingsNotice =
  | { kind: "feeSaved" }
  | { kind: "madeLive"; state: string }
  | { kind: "madeLiveNotShown"; state: string }
  | { kind: "failed" };

/** The Commission's settings: its fee, and every member state, each with a button to make it live. */
function CompactSettingsPage() {
  const { t } = useTranslation("settings");
  const router = useRouter();
  const [settings, setSettings] = useState<CompactSettings | null>(null);
  const [failed, setFailed] = useState(false);
  const [notice, setNotice] = useState<CompactSettingsNotice | null>(null);
  const [isFeeInvalid, setIsFeeInvalid] = useState(false);
  // While the fee saves, its form is disabled so it can't be sent twice.
  const [isSavingFee, setIsSavingFee] = useState(false);
  const [noStateChosen, setNoStateChosen] = useState(false);
  const feeForm = useForm<{ fee: string }>();
  const addMemberForm = useForm<{ addMember: string | null }>();

  /** Shows `loaded` on the page, and puts its fee in the fee form. */
  const showCompactSettings = useCallback(
    (loaded: CompactSettings) => {
      setSettings(loaded);
      feeForm.reset({ fee: centsToDollars(loaded.compact_fee_cents) });
    },
    [feeForm],
  );

  useEffect(() => {
    loadCompactSettings()
      .then(showCompactSettings)
      .catch(() => setFailed(true));
  }, [showCompactSettings]);

  const saveFee = (event: FormEvent) => {
    event.preventDefault();
    const cents = dollarsToCents(feeForm.getValues("fee"));
    setIsFeeInvalid(cents === null);
    setNotice(null);
    if (cents === null || isSavingFee) return;
    setIsSavingFee(true);
    saveCompactFee(cents)
      .then((saved) => {
        showCompactSettings(saved);
        setNotice({ kind: "feeSaved" });
      })
      .catch(() => setNotice({ kind: "failed" }))
      .finally(() => setIsSavingFee(false));
  };

  const makeLive = (state: StateStatus) => {
    setNotice(null);
    makeStateLive(state.code).then(
      // The state is live once this succeeds, so a failed reload is not a failed change.
      () =>
        loadCompactSettings()
          .then((loaded) => {
            showCompactSettings(loaded);
            setNotice({ kind: "madeLive", state: state.name });
          })
          .catch(() =>
            setNotice({ kind: "madeLiveNotShown", state: state.name }),
          ),
      () => setNotice({ kind: "failed" }),
    );
  };

  const addMember = (event: FormEvent) => {
    event.preventDefault();
    const stateCode = addMemberForm.getValues("addMember");
    setNoStateChosen(!stateCode);
    if (stateCode) router.push(`/settings/state?code=${stateCode}`);
  };

  if (failed) return <LoadFailed />;
  if (!settings) return null;
  const members = settings.states.filter((state) => state.is_member);
  const nonMemberStates = settings.states.filter((state) => !state.is_member);
  return (
    <>
      <PageHeading title={t("compact.title")} />
      {notice?.kind === "failed" && (
        <AlertBanner type="error" heading={t("errors.heading")}>
          {t("errors.save")}
        </AlertBanner>
      )}
      {notice?.kind === "feeSaved" && (
        <AlertBanner type="success" slim>
          {t("compact.feeSaved")}
        </AlertBanner>
      )}
      {notice?.kind === "madeLive" && (
        <AlertBanner type="success" slim>
          {t("compact.madeLive", { state: notice.state })}
        </AlertBanner>
      )}
      {notice?.kind === "madeLiveNotShown" && (
        <AlertBanner type="warning" slim>
          {t("compact.madeLiveNotShown", { state: notice.state })}
        </AlertBanner>
      )}
      <FormProvider {...feeForm}>
        <Form onSubmit={saveFee} large noValidate>
          <h2>{t("compact.feeHeading")}</h2>
          {isFeeInvalid && (
            <ErrorSummary
              heading={t("fix.heading")}
              items={[{ id: "fee", message: t("fix.fee") }]}
            />
          )}
          <fieldset disabled={isSavingFee} className="usa-fieldset">
            <FeeField
              id="fee"
              label={t("compact.fee")}
              hint={t("compact.feeHint")}
              error={isFeeInvalid ? t("fix.fee") : undefined}
            />
            <p>{t("state.feeHistory")}</p>
            <Button type="submit">{t("compact.saveFee")}</Button>
          </fieldset>
        </Form>
      </FormProvider>
      <h2>{t("compact.statesHeading")}</h2>
      <p>{t("compact.statesIntro")}</p>
      <StatesTable states={members} onMakeLive={makeLive} />
      <p>{t("compact.statesFootnote")}</p>
      <FormProvider {...addMemberForm}>
        <Form onSubmit={addMember} noValidate>
          <SelectField
            id="addMember"
            label={t("compact.addMember")}
            hint={t("compact.addMemberHint")}
            options={nonMemberStates.map((state) => [state.code, state.name])}
            error={noStateChosen ? t("compact.chooseState") : undefined}
          />
          <Button type="submit">{t("compact.add")}</Button>
        </Form>
      </FormProvider>
    </>
  );
}

/** A state administrator's own state's settings. */
function OwnStateSettings({ stateCode }: { stateCode: string }) {
  const [settings, setSettings] = useState<StateSettings | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    loadStateSettings(stateCode)
      .then(setSettings)
      .catch(() => setFailed(true));
  }, [stateCode]);

  if (failed) return <LoadFailed />;
  if (!settings) return null;
  return (
    <StateSettingsForm
      settings={settings}
      onSave={(body) => saveStateSettings(stateCode, body)}
    />
  );
}

/** The settings the signed-in user may change: the Commission's, their own state's for a state administrator, or a message that they have none. */
function SettingsForSignedInUser() {
  const { t } = useTranslation("settings");
  const { user } = useCurrentUser();
  if (!user) return null;
  let page = (
    <AlertBanner type="info" slim>
      {t("errors.noAccess")}
    </AlertBanner>
  );
  if (portalFor(user.permissions) === "commission")
    page = <CompactSettingsPage />;
  else if (user.state_code && user.permissions.includes("admin"))
    page = <OwnStateSettings stateCode={user.state_code} />;
  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12">{page}</div>
        </div>
      </div>
    </div>
  );
}

/** The settings page: the Commission's for a Commission user, the state's own for a state administrator. */
export default function Page() {
  return (
    <ProtectedRoute>
      <SettingsForSignedInUser />
    </ProtectedRoute>
  );
}
