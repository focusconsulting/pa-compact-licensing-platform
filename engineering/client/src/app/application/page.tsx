"use client";

import {
  Button,
  Fieldset,
  Form,
  ProcessList,
  ProcessListHeading,
  ProcessListItem,
} from "@trussworks/react-uswds";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import { DateFields } from "src/components/DateFields";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { SelectField } from "src/components/SelectField";
import StepIndicator from "src/components/StepIndicator";
import { TextField } from "src/components/TextField";
import {
  Application,
  ApplicationError,
  Profile,
  State,
  loadApplications,
  loadProfile,
  loadStates,
  findEditableApplication,
  saveApplication,
  saveProfile,
  startApplication,
} from "src/lib/application";
import { formatDate } from "src/lib/dates";

interface LicenseAndDetailsValues {
  residenceLine1: string;
  residenceLine2: string;
  residenceCity: string;
  residenceRegion: string | null;
  residenceZip: string;
  sqlStateCode: string | null;
  licenseNumber: string;
  licenseExpires: string | null;
  dateOfBirth: string | null;
  otherFirstName: string;
  otherMiddleName: string;
  otherLastName: string;
  otherSuffix: string;
  nccpa: string;
}

type ErrorKey = "load" | "save" | "stateNotLive" | "otherNameLastName";

interface ApplicationFormData {
  application?: Application;
  profile: Profile;
  states: State[];
}

const blankToNull = (value: string) => value.trim() || null;

function initialFormValues({
  application,
  profile,
}: ApplicationFormData): LicenseAndDetailsValues {
  const [firstOtherName] = profile.other_names;
  return {
    residenceLine1: profile.residence?.line1 ?? "",
    residenceLine2: profile.residence?.line2 ?? "",
    residenceCity: profile.residence?.city ?? "",
    residenceRegion: profile.residence?.region ?? null,
    residenceZip: profile.residence?.postal_code ?? "",
    sqlStateCode: application?.sql_state_code ?? null,
    licenseNumber: application?.claimed_license_number ?? "",
    licenseExpires: application?.claimed_license_expires_on ?? null,
    dateOfBirth: profile.date_of_birth ?? null,
    otherFirstName: firstOtherName?.first_name ?? "",
    otherMiddleName: firstOtherName?.middle_name ?? "",
    otherLastName: firstOtherName?.last_name ?? "",
    otherSuffix: firstOtherName?.name_suffix ?? "",
    nccpa: profile.nccpa_certification_number ?? "",
  };
}

/** A detail a state has verified. It is shown as text, not as an input. */
function VerifiedDetail({ label, value }: { label: string; value: string }) {
  return (
    <div className="margin-top-3">
      <p className="text-bold margin-bottom-05">{label}</p>
      <p className="margin-top-0">{value}</p>
    </div>
  );
}

/**
 * The form for step 1 of the application: where the PA lives, their state of qualifying license,
 * their license, and details about them.
 */
function LicenseAndDetails({ loaded }: { loaded: ApplicationFormData }) {
  const { t } = useTranslation(["application", "address", "basic", "status"]);
  const router = useRouter();
  const form = useForm<LicenseAndDetailsValues>({
    defaultValues: initialFormValues(loaded),
  });
  const [errorKey, setErrorKey] = useState<ErrorKey | null>(null);
  const { application, profile, states } = loaded;
  const liveStates = states.filter((state) => state.is_live);
  const isDraft = !application || application.status === "draft";
  const verified = new Set(profile.verified_fields);
  // The PA cannot change a field a state has verified. The API still lets them fill in a verified
  // field that is empty, so the form asks for it.
  const dateOfBirthIsVerified =
    verified.has("date_of_birth") && profile.date_of_birth != null;
  const nccpaIsVerified =
    verified.has("nccpa_certification_number") &&
    profile.nccpa_certification_number != null;
  const otherNamesAreVerified = verified.has("other_names");

  async function saveAnswers(values: LicenseAndDetailsValues) {
    setErrorKey(null);
    const otherName = {
      first_name: blankToNull(values.otherFirstName),
      middle_name: blankToNull(values.otherMiddleName),
      last_name: blankToNull(values.otherLastName),
      name_suffix: blankToNull(values.otherSuffix),
    };
    if (
      !otherNamesAreVerified &&
      !otherName.last_name &&
      (otherName.first_name || otherName.middle_name || otherName.name_suffix)
    ) {
      setErrorKey("otherNameLastName");
      return;
    }
    try {
      await saveProfile({
        residence: {
          line1: values.residenceLine1,
          line2: blankToNull(values.residenceLine2),
          city: values.residenceCity,
          region: values.residenceRegion,
          postal_code: blankToNull(values.residenceZip),
          country_code: "US",
        },
        ...(dateOfBirthIsVerified ? {} : { date_of_birth: values.dateOfBirth }),
        ...(nccpaIsVerified
          ? {}
          : { nccpa_certification_number: values.nccpa }),
        ...(otherNamesAreVerified
          ? {}
          : {
              other_names: [
                ...(otherName.last_name
                  ? [{ ...otherName, last_name: otherName.last_name }]
                  : []),
                ...profile.other_names.slice(1),
              ],
            }),
      });
      const savedApplication =
        application ?? (await startApplication(values.sqlStateCode as string));
      const stateChanged =
        isDraft && savedApplication.sql_state_code !== values.sqlStateCode;
      await saveApplication(savedApplication.id, {
        claimed_license_number: values.licenseNumber,
        claimed_license_expires_on: values.licenseExpires,
        ...(stateChanged ? { sql_state_code: values.sqlStateCode } : {}),
      });
      router.push("/application/statements");
    } catch (error) {
      const notLive =
        error instanceof ApplicationError && error.code === "STATE_NOT_LIVE";
      setErrorKey(notLive ? "stateNotLive" : "save");
    }
  }

  return (
    <FormProvider {...form}>
      <Form onSubmit={form.handleSubmit(saveAnswers)} large>
        <PageHeading title={t("start.title")} intro={t("start.intro")} />
        {application?.status === "info_requested" && (
          <AlertBanner
            type="warning"
            heading={t("status:application.info_requested")}
          >
            {application.request_note}
          </AlertBanner>
        )}
        {errorKey && (
          <AlertBanner type="error" heading={t("errors.heading")}>
            {t(`errors.${errorKey}`)}
          </AlertBanner>
        )}
        <p className="text-base">{t("required")}</p>
        <Fieldset
          legend={t("start.residence")}
          className="legend-lg margin-top-3"
        >
          <span className="usa-hint">{t("start.residenceHint")}</span>
          <TextField
            id="residenceLine1"
            label={t("address:fields.address.address1Title")}
          />
          <TextField
            id="residenceLine2"
            label={t("address:fields.address.address2Title")}
            optional
          />
          <TextField
            id="residenceCity"
            label={t("address:fields.address.cityTitle")}
          />
          <SelectField
            id="residenceRegion"
            label={t("address:fields.address.stateTitle")}
            options={states.map((state) => [state.code, state.name])}
            required
          />
          <TextField
            id="residenceZip"
            label={t("address:fields.address.zipTitle")}
          />
        </Fieldset>
        {isDraft && (
          <>
            <h2>{t("start.sqlHeading")}</h2>
            <SelectField
              id="sqlStateCode"
              label={t("start.state")}
              hint={t("start.stateHint")}
              options={liveStates.map((state) => [state.code, state.name])}
              required
            />
          </>
        )}
        <h2>{t("start.licenseHeading")}</h2>
        <TextField id="licenseNumber" label={t("start.licenseNumber")} />
        <Fieldset legend={t("start.licenseExpires")} className="margin-top-3">
          <DateFields id="licenseExpires" name="" />
        </Fieldset>
        {dateOfBirthIsVerified ? (
          <VerifiedDetail
            label={t("start.dateOfBirth")}
            value={formatDate(String(profile.date_of_birth))}
          />
        ) : (
          <Fieldset legend={t("start.dateOfBirth")} className="margin-top-3">
            <DateFields id="dateOfBirth" name="" />
          </Fieldset>
        )}
        <h2>{t("start.detailsHeading")}</h2>
        {otherNamesAreVerified ? (
          profile.other_names.length > 0 && (
            <VerifiedDetail
              label={t("start.otherNames")}
              value={profile.other_names
                .map((name) =>
                  [
                    name.first_name,
                    name.middle_name,
                    name.last_name,
                    name.name_suffix,
                  ]
                    .filter(Boolean)
                    .join(" "),
                )
                .join(", ")}
            />
          )
        ) : (
          <Fieldset legend={t("start.otherNames")}>
            <TextField
              id="otherFirstName"
              label={t("basic:fields.name.firstNameTitle")}
              optional
            />
            <TextField
              id="otherMiddleName"
              label={t("basic:fields.name.middleNameTitle")}
              optional
            />
            <TextField
              id="otherLastName"
              label={t("basic:fields.name.lastNameTitle")}
              optional
              showOptional={false}
            />
            <TextField
              id="otherSuffix"
              label={t("basic:fields.name.suffixTitle")}
              optional
            />
          </Fieldset>
        )}
        {nccpaIsVerified ? (
          <VerifiedDetail
            label={t("start.nccpa")}
            value={String(profile.nccpa_certification_number)}
          />
        ) : (
          <TextField id="nccpa" label={t("start.nccpa")} />
        )}
        <Button type="submit" className="margin-top-4">
          {t("start.continue")}
        </Button>
      </Form>
    </FormProvider>
  );
}

/** Shown before step 1: how applying works, and what to have ready. */
function Intro({ onStart }: { onStart: () => void }) {
  const { t } = useTranslation("application");
  const steps = ["step1", "step2", "step3", "step4"] as const;
  const thingsToHaveReady = [
    "readyResidence",
    "readyLicense",
    "readyBirth",
    "readyNccpa",
  ] as const;
  return (
    <>
      <PageHeading title={t("intro.title")} />
      <h2>{t("intro.howHeading")}</h2>
      <ProcessList>
        {steps.map((step) => (
          <ProcessListItem key={step}>
            <ProcessListHeading type="p" className="font-sans-md text-normal">
              {t(`intro.${step}`)}
            </ProcessListHeading>
          </ProcessListItem>
        ))}
      </ProcessList>
      <p className="text-bold">{t("intro.haveReady")}</p>
      <ul className="usa-list">
        {thingsToHaveReady.map((item) => (
          <li key={item}>{t(`intro.${item}`)}</li>
        ))}
      </ul>
      <Button type="button" onClick={onStart}>
        {t("intro.start")}
      </Button>
    </>
  );
}

/** Loads the PA's application, profile, and the states, then shows the introduction or step 1. A PA with nothing left to fill in is sent to the page for where their application stands. */
function StartPage() {
  const { t } = useTranslation("application");
  const router = useRouter();
  const [loaded, setLoaded] = useState<ApplicationFormData | null>(null);
  const [failed, setFailed] = useState(false);
  const [started, setStarted] = useState(false);

  useEffect(() => {
    let isLatestRequest = true;
    Promise.all([loadApplications(), loadProfile(), loadStates()])
      .then(([applications, profile, states]) => {
        if (applications.some((each) => each.status === "eligible")) {
          router.replace("/dashboard");
          return;
        }
        const application = findEditableApplication(applications);
        if (
          !application &&
          applications.some((each) => each.status === "submitted")
        ) {
          router.replace("/application/received");
          return;
        }
        if (isLatestRequest) setLoaded({ application, profile, states });
      })
      .catch(() => {
        if (isLatestRequest) setFailed(true);
      });
    return () => {
      isLatestRequest = false;
    };
  }, [router]);

  return (
    <div className="usa-section">
      <div className="grid-container">
        <div className="grid-row">
          <div className="grid-col-12 desktop:grid-col-8">
            {failed && (
              <AlertBanner type="error" heading={t("errors.heading")}>
                {t("errors.load")}
              </AlertBanner>
            )}
            {loaded && !loaded.application && !started && (
              <Intro onStart={() => setStarted(true)} />
            )}
            {loaded && (loaded.application || started) && (
              <>
                <StepIndicator
                  steps={[t("steps.license"), t("steps.statements")]}
                  current={0}
                />
                <LicenseAndDetails loaded={loaded} />
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/** The first step of the participation application, for a signed-in PA. */
export default function Page() {
  return (
    <ProtectedRoute>
      <StartPage />
    </ProtectedRoute>
  );
}
