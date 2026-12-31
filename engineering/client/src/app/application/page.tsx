"use client";

import {
  Button,
  Fieldset,
  Form,
  Label,
  ProcessList,
  ProcessListHeading,
  ProcessListItem,
  Textarea,
} from "@trussworks/react-uswds";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import AlertBanner from "src/components/AlertBanner";
import { DateFields } from "src/components/DateFields";
import ErrorSummary from "src/components/ErrorSummary";
import {
  FilePickerField,
  UploadedDocument,
} from "src/components/FilePickerField";
import PageHeading from "src/components/PageHeading";
import ProtectedRoute from "src/components/ProtectedRoute";
import { SelectField } from "src/components/SelectField";
import StepIndicator from "src/components/StepIndicator";
import { TextField } from "src/components/TextField";
import {
  Application,
  Profile,
  State,
  loadApplications,
  loadProfile,
  loadStates,
  nameOfState,
  findEditableApplication,
  saveApplication,
  saveProfile,
  startApplication,
} from "src/lib/application";
import { ApiError } from "src/lib/apiError";
import { formatDate, isRealDate } from "src/lib/dates";

interface LicenseAndDetailsValues {
  residenceLine1: string;
  residenceLine2: string;
  residenceCity: string;
  residenceRegion: string | null;
  residenceZip: string;
  qualifyingLicenseStateCode: string | null;
  licenseNumber: string;
  licenseExpires: string | null;
  dateOfBirth: string | null;
  otherFirstName: string;
  otherMiddleName: string;
  otherLastName: string;
  otherSuffix: string;
  nccpa: string;
  responseNote: string;
  document?: UploadedDocument;
}

type ErrorKey = "load" | "save" | "stateNotLive";

/** The fields the first step requires. Each has a message under `fix` in `src/i18n/en/application.json` that says what to fix when it is empty. */
const REQUIRED_FIELDS = [
  "residenceLine1",
  "residenceCity",
  "residenceRegion",
  "residenceZip",
  "qualifyingLicenseStateCode",
  "licenseNumber",
  "licenseExpires",
  "dateOfBirth",
  "nccpa",
] as const;
type RequiredField = (typeof REQUIRED_FIELDS)[number];
const DATE_FIELDS = ["licenseExpires", "dateOfBirth"] as const;
/** A date filled in with a day that does not exist, such as day 99, or a year that is not four digits. */
type DateNotReal = `${(typeof DATE_FIELDS)[number]}NotReal`;
/**
 * Something the PA must fix before continuing: a required field left empty, a date that is not
 * real, the last name of another name they started to give, or `document` while the file they
 * chose is still being uploaded or scanned.
 */
type FieldToFix = RequiredField | DateNotReal | "otherLastName" | "document";
/** The fields in the order the page asks for them. The error summary lists what to fix in the same order. */
const FIELDS_IN_PAGE_ORDER: FieldToFix[] = [
  "document",
  "residenceLine1",
  "residenceCity",
  "residenceRegion",
  "residenceZip",
  "qualifyingLicenseStateCode",
  "licenseNumber",
  "licenseExpires",
  "licenseExpiresNotReal",
  "dateOfBirth",
  "dateOfBirthNotReal",
  "otherLastName",
  "nccpa",
];
/** The first input of each date field, the month, which the error summary's link moves to. */
const FIRST_INPUT_OF_DATE_FIELD: Partial<Record<FieldToFix, string>> = {
  licenseExpires: "licenseExpiresMonth",
  licenseExpiresNotReal: "licenseExpiresMonth",
  dateOfBirth: "dateOfBirthMonth",
  dateOfBirthNotReal: "dateOfBirthMonth",
};

interface ApplicationFormData {
  application?: Application;
  profile: Profile;
  states: State[];
}

const blankToNull = (value: string) => value.trim() || null;

/**
 * Returns the document the PA uploaded in reply to the state's request for information, in the
 * form the file field takes, when its malware scan is in `scanStatus`. Returns undefined for
 * any other status, so a file the scan refused is never shown as uploaded.
 */
function responseDocumentWithScanStatus(
  application: Application | undefined,
  scanStatus: "clean" | "pending",
): UploadedDocument | undefined {
  const document = application?.response_document;
  return document?.scan_status === scanStatus
    ? { id: document.id, fileName: document.file_name }
    : undefined;
}

/** Returns the dates the PA filled in that are not real, each as the name of what to fix. */
function findDatesNotReal(values: LicenseAndDetailsValues): DateNotReal[] {
  return DATE_FIELDS.filter((field) => {
    const date = values[field];
    return date !== null && !isRealDate(date);
  }).map((field) => `${field}NotReal` as const);
}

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
    qualifyingLicenseStateCode:
      application?.qualifying_license_state_code ?? null,
    licenseNumber: application?.claimed_license_number ?? "",
    licenseExpires: application?.claimed_license_expires_on ?? null,
    dateOfBirth: profile.date_of_birth ?? null,
    otherFirstName: firstOtherName?.first_name ?? "",
    otherMiddleName: firstOtherName?.middle_name ?? "",
    otherLastName: firstOtherName?.last_name ?? "",
    otherSuffix: firstOtherName?.name_suffix ?? "",
    nccpa: profile.nccpa_certification_number ?? "",
    responseNote: application?.response_note ?? "",
    document: responseDocumentWithScanStatus(application, "clean"),
  };
}

/** A detail a state has verified. It is shown as text, not as an input, with which state verified it and when. */
function VerifiedDetail({
  label,
  value,
  verifiedBy,
}: {
  label: string;
  value: string;
  verifiedBy: string;
}) {
  return (
    <div className="margin-top-3">
      <p className="text-bold margin-bottom-05">{label}</p>
      <p className="margin-y-0">{value}</p>
      <p className="usa-hint margin-top-05">{verifiedBy}</p>
    </div>
  );
}

/** A date asked for as a month, a day, and a year. `error` is what to fix, shown under the legend. */
function DateQuestion({
  id,
  legend,
  error,
}: {
  id: string;
  legend: string;
  error?: string;
}) {
  // The wrapper is there with or without an error. If it were added only when an error
  // appears, React would build the inputs again and lose what the PA typed.
  return (
    <div className={error ? "usa-form-group usa-form-group--error" : undefined}>
      <Fieldset
        legend={legend}
        className="margin-top-3"
        aria-describedby={error ? `${id}Error` : undefined}
      >
        {error && (
          <span className="usa-error-message" id={`${id}Error`}>
            {error}
          </span>
        )}
        <DateFields id={id} name="" error={Boolean(error)} />
      </Fieldset>
    </div>
  );
}

/** A banner with what the state asked for, when it asked, and the date to resubmit by. */
function InformationRequest({
  application,
  stateName,
}: {
  application: Application;
  stateName: string;
}) {
  const { t } = useTranslation("application");
  return (
    <AlertBanner
      type="info"
      heading={t("update.alertHeading", { state: stateName })}
    >
      <span className="display-block">{application.request_note}</span>
      <span className="display-block margin-top-2">
        {t("update.askedOn", {
          asked: formatDate(String(application.requested_at)),
          due: formatDate(String(application.resubmit_by)),
        })}
      </span>
    </AlertBanner>
  );
}

/**
 * The form for step 1 of the application: where the PA lives, their state of qualifying license,
 * their license, and details about them. When the state has asked for more information, the form
 * also shows the request, and takes a reply and a document.
 */
function LicenseAndDetails({ loaded }: { loaded: ApplicationFormData }) {
  const { t } = useTranslation(["application", "address", "basic", "common"]);
  const router = useRouter();
  const form = useForm<LicenseAndDetailsValues>({
    defaultValues: initialFormValues(loaded),
  });
  const [errorKey, setErrorKey] = useState<ErrorKey | null>(null);
  const { application, profile, states } = loaded;
  const liveStates = states.filter((state) => state.is_live);
  const isDraft = !application || application.status === "draft";
  const { verified } = profile;
  // The PA cannot change a field a state has verified. The API still lets them fill in a verified
  // field that is empty, so the form asks for it.
  const dateOfBirthIsVerified =
    "date_of_birth" in verified && profile.date_of_birth != null;
  const nccpaIsVerified =
    "nccpa_certification_number" in verified &&
    profile.nccpa_certification_number != null;
  const otherNamesAreVerified = "other_names" in verified;
  const verifiedBy = (field: string) =>
    t("start.verifiedBy", {
      state: nameOfState(states, verified[field].state_code),
      date: formatDate(verified[field].verified_at),
    });
  const informationRequested = application?.status === "info_requested";
  const responseNoteField = form.register("responseNote");
  const [fieldsToFix, setFieldsToFix] = useState<FieldToFix[]>([]);
  const [uploadInProgress, setUploadInProgress] = useState(false);
  const fixMessage = (field: FieldToFix) =>
    fieldsToFix.includes(field) ? t(`fix.${field}`) : undefined;

  // `StartPage` already checked that the application's state is listed, so this does not throw.
  // A PA who has not started an application has no state yet.
  const stateName = application
    ? nameOfState(states, application.qualifying_license_state_code)
    : "";

  async function saveAnswers(values: LicenseAndDetailsValues) {
    setErrorKey(null);
    const otherName = {
      first_name: blankToNull(values.otherFirstName),
      middle_name: blankToNull(values.otherMiddleName),
      last_name: blankToNull(values.otherLastName),
      name_suffix: blankToNull(values.otherSuffix),
    };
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
        application ??
        (await startApplication(values.qualifyingLicenseStateCode as string));
      const stateChanged =
        isDraft &&
        savedApplication.qualifying_license_state_code !==
          values.qualifyingLicenseStateCode;
      await saveApplication(savedApplication.id, {
        claimed_license_number: values.licenseNumber,
        claimed_license_expires_on: values.licenseExpires,
        ...(stateChanged
          ? { qualifying_license_state_code: values.qualifyingLicenseStateCode }
          : {}),
        ...(informationRequested ? { response_note: values.responseNote } : {}),
      });
      router.push("/application/statements");
    } catch (error) {
      const notLive =
        error instanceof ApiError && error.code === "STATE_NOT_LIVE";
      setErrorKey(notLive ? "stateNotLive" : "save");
    }
  }

  const validateThenSave = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    const fieldsRequiredNow = REQUIRED_FIELDS.filter(
      (field) =>
        (field !== "qualifyingLicenseStateCode" || isDraft) &&
        (field !== "dateOfBirth" || !dateOfBirthIsVerified) &&
        (field !== "nccpa" || !nccpaIsVerified),
    );
    const toFix: FieldToFix[] = [
      ...fieldsRequiredNow.filter(
        (field) => !String(values[field] ?? "").trim(),
      ),
      ...findDatesNotReal(values),
    ];
    if (uploadInProgress) toFix.push("document");
    const startedAnotherName = [
      values.otherFirstName,
      values.otherMiddleName,
      values.otherSuffix,
    ].some((part) => part.trim());
    if (
      !otherNamesAreVerified &&
      startedAnotherName &&
      !values.otherLastName.trim()
    ) {
      toFix.push("otherLastName");
    }
    setFieldsToFix(
      FIELDS_IN_PAGE_ORDER.filter((field) => toFix.includes(field)),
    );
    if (toFix.length === 0) void saveAnswers(values);
  };

  return (
    <FormProvider {...form}>
      <Form onSubmit={validateThenSave} large noValidate>
        <PageHeading
          title={t(informationRequested ? "update.title" : "start.title")}
        />
        {fieldsToFix.length > 0 && (
          <ErrorSummary
            heading={t("fix.continue")}
            items={fieldsToFix.map((field) => ({
              id: FIRST_INPUT_OF_DATE_FIELD[field] ?? field,
              message: t(`fix.${field}`),
            }))}
          />
        )}
        {informationRequested ? (
          <InformationRequest application={application} stateName={stateName} />
        ) : (
          <p className="usa-intro margin-top-0">{t("start.intro")}</p>
        )}
        {errorKey && (
          <AlertBanner type="error" heading={t("errors.heading")}>
            {t(`errors.${errorKey}`)}
          </AlertBanner>
        )}
        <p className="text-base">{t("required")}</p>
        {informationRequested && (
          <>
            <Label htmlFor="responseNote" hint={t("common:optionalText")}>
              {t("update.reply", { state: stateName })}
            </Label>
            <div className="usa-hint" id="responseNoteHint">
              {t("update.replyHint", { state: stateName })}
            </div>
            <Textarea
              id="responseNote"
              aria-describedby="responseNoteHint"
              maxLength={4000}
              inputRef={responseNoteField.ref}
              name={responseNoteField.name}
              onChange={responseNoteField.onChange}
              onBlur={responseNoteField.onBlur}
            />
            <FilePickerField
              id="document"
              label={t("update.upload")}
              kind="information_response"
              hint={t("update.uploadHint", { state: stateName })}
              optional
              scanningDocument={responseDocumentWithScanStatus(
                application,
                "pending",
              )}
              onInProgressChange={setUploadInProgress}
            />
          </>
        )}
        <Fieldset
          legend={t("start.residence")}
          className="legend-lg margin-top-3"
        >
          <span className="usa-hint">{t("start.residenceHint")}</span>
          <TextField
            id="residenceLine1"
            label={t("start.streetAddress")}
            error={fixMessage("residenceLine1")}
          />
          <TextField
            id="residenceLine2"
            label={t("address:fields.address.address2Title")}
            optional
          />
          <TextField
            id="residenceCity"
            label={t("start.city")}
            error={fixMessage("residenceCity")}
          />
          <SelectField
            id="residenceRegion"
            label={t("address:fields.address.stateTitle")}
            options={states.map((state) => [state.code, state.name])}
            required
            error={fixMessage("residenceRegion")}
          />
          <TextField
            id="residenceZip"
            label={t("address:fields.address.zipTitle")}
            error={fixMessage("residenceZip")}
          />
        </Fieldset>
        <h2>{t("start.stateOfQualifyingLicenseHeading")}</h2>
        {isDraft ? (
          <SelectField
            id="qualifyingLicenseStateCode"
            label={t("start.state")}
            hint={t("start.stateHint")}
            options={liveStates.map((state) => [state.code, state.name])}
            required
            error={fixMessage("qualifyingLicenseStateCode")}
          />
        ) : (
          <p>{stateName}</p>
        )}
        <h2>{t("start.licenseHeading")}</h2>
        <TextField
          id="licenseNumber"
          label={t("start.licenseNumber")}
          error={fixMessage("licenseNumber")}
        />
        <DateQuestion
          id="licenseExpires"
          legend={t("start.licenseExpires")}
          error={
            fixMessage("licenseExpires") ?? fixMessage("licenseExpiresNotReal")
          }
        />
        {dateOfBirthIsVerified ? (
          <VerifiedDetail
            label={t("start.dateOfBirth")}
            value={formatDate(String(profile.date_of_birth))}
            verifiedBy={verifiedBy("date_of_birth")}
          />
        ) : (
          <DateQuestion
            id="dateOfBirth"
            legend={t("start.dateOfBirth")}
            error={
              fixMessage("dateOfBirth") ?? fixMessage("dateOfBirthNotReal")
            }
          />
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
              verifiedBy={verifiedBy("other_names")}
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
              error={fixMessage("otherLastName")}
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
            verifiedBy={verifiedBy("nccpa_certification_number")}
          />
        ) : (
          <TextField
            id="nccpa"
            label={t("start.nccpa")}
            error={fixMessage("nccpa")}
          />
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
        // `nameOfState` throws for a state code that is not listed. Calling it here fails the
        // load, so that showing the page later cannot throw.
        if (application)
          nameOfState(states, application.qualifying_license_state_code);
        Object.values(profile.verified).forEach((verification) =>
          nameOfState(states, verification.state_code),
        );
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
