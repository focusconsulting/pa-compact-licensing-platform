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
  ApplicationError,
  Profile,
  State,
  loadApplications,
  loadProfile,
  loadStates,
  loadUnattached,
  nameOfState,
  openApplication,
  saveApplication,
  saveProfile,
  startApplication,
} from "src/lib/application";
import { formatDate } from "src/lib/dates";

interface StartValues {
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
  responseNote: string;
  document?: UploadedDocument;
}

type ErrorKey = "load" | "save" | "stateNotLive";

/** The answers step 1 requires, each with what to fix when it is missing. */
const REQUIRED = [
  "residenceLine1",
  "residenceCity",
  "residenceRegion",
  "residenceZip",
  "sqlStateCode",
  "licenseNumber",
  "licenseExpires",
  "dateOfBirth",
  "nccpa",
] as const;
type Required = (typeof REQUIRED)[number];
/** A required answer that's missing, or another name given without its last name. */
type Fixable = Required | "otherLastName";
/** The order the questions come in on the page, which the error summary keeps. */
const ON_PAGE: Fixable[] = [
  "residenceLine1",
  "residenceCity",
  "residenceRegion",
  "residenceZip",
  "sqlStateCode",
  "licenseNumber",
  "licenseExpires",
  "dateOfBirth",
  "otherLastName",
  "nccpa",
];
/** A date question's summary link goes to its month. */
const DATES: Partial<Record<Fixable, string>> = {
  licenseExpires: "licenseExpiresMonth",
  dateOfBirth: "dateOfBirthMonth",
};

interface Loaded {
  application?: Application;
  profile: Profile;
  states: State[];
  /** While the state waits on information: the upload the PA already chose, if any. */
  upload?: UploadedDocument;
}

const blankToNull = (value: string) => value.trim() || null;

function defaults({ application, profile, upload }: Loaded): StartValues {
  const [other] = profile.other_names;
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
    otherFirstName: other?.first_name ?? "",
    otherMiddleName: other?.middle_name ?? "",
    otherLastName: other?.last_name ?? "",
    otherSuffix: other?.name_suffix ?? "",
    nccpa: profile.nccpa_certification_number ?? "",
    responseNote: application?.response_note ?? "",
    document: upload,
  };
}

/** A detail the state verified: shown, not editable, with who verified it and when. */
function Fixed({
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

/** A month, day, and year question, with what to fix under its legend. */
function DateQuestion({
  id,
  legend,
  error,
}: {
  id: string;
  legend: string;
  error?: string;
}) {
  const question = (
    <Fieldset legend={legend} className="margin-top-3">
      {error && (
        <span className="usa-error-message" id={`${id}Error`}>
          {error}
        </span>
      )}
      <DateFields id={id} name="" error={Boolean(error)} />
    </Fieldset>
  );
  return error ? (
    <div className="usa-form-group usa-form-group--error">{question}</div>
  ) : (
    question
  );
}

/** What the state asked for, when, and by when to resubmit. */
function InformationRequest({
  application,
  state,
}: {
  application: Application;
  state: string;
}) {
  const { t } = useTranslation("application");
  return (
    <AlertBanner type="info" heading={t("update.alertHeading", { state })}>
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

/** Step 1 of the application: where the PA lives, their state of qualifying license, their license, and details. When the state asked for more, it also shows what the state asked for. */
function LicenseAndDetails({ loaded }: { loaded: Loaded }) {
  const { t } = useTranslation(["application", "address", "basic", "common"]);
  const router = useRouter();
  const form = useForm<StartValues>({ defaultValues: defaults(loaded) });
  const [error, setError] = useState<ErrorKey | null>(null);
  const { application, profile, states } = loaded;
  // The states a PA can join with: live, and able to be a state of qualifying license.
  const joinable = states.filter(
    (s) => s.is_member && s.is_live && s.accepts_sql_applications,
  );
  const draft = !application || application.status === "draft";
  const { verified } = profile;
  // A verified field that is still empty stays the PA's to fill in, as the API allows.
  const fixedDateOfBirth =
    "date_of_birth" in verified && profile.date_of_birth != null;
  const fixedNccpa =
    "nccpa_certification_number" in verified &&
    profile.nccpa_certification_number != null;
  const fixedOtherNames = "other_names" in verified;
  const verifiedBy = (field: string) =>
    t("start.verifiedBy", {
      state: nameOfState(states, verified[field].state_code),
      date: formatDate(verified[field].verified_at),
    });
  const asked = application?.status === "info_requested";
  const reply = form.register("responseNote");
  const [missing, setMissing] = useState<Fixable[]>([]);
  const fix = (field: Fixable) =>
    missing.includes(field) ? t(`fix.${field}`) : undefined;

  // The loader checked an application's state is listed; a new one has none yet.
  const state = application
    ? nameOfState(states, application.sql_state_code)
    : "";

  async function save(values: StartValues) {
    setError(null);
    const other = {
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
        ...(fixedDateOfBirth ? {} : { date_of_birth: values.dateOfBirth }),
        ...(fixedNccpa ? {} : { nccpa_certification_number: values.nccpa }),
        ...(fixedOtherNames
          ? {}
          : {
              other_names: [
                ...(other.last_name
                  ? [{ ...other, last_name: other.last_name }]
                  : []),
                ...profile.other_names.slice(1),
              ],
            }),
      });
      const current =
        application ?? (await startApplication(values.sqlStateCode as string));
      const moved = draft && current.sql_state_code !== values.sqlStateCode;
      await saveApplication(current.id, {
        claimed_license_number: values.licenseNumber,
        claimed_license_expires_on: values.licenseExpires,
        ...(moved ? { sql_state_code: values.sqlStateCode } : {}),
        ...(asked ? { response_note: values.responseNote } : {}),
      });
      router.push("/application/statements");
    } catch (e) {
      const notLive =
        e instanceof ApplicationError && e.code === "STATE_NOT_LIVE";
      setError(notLive ? "stateNotLive" : "save");
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const values = form.getValues();
    const asks = REQUIRED.filter(
      (field) =>
        (field !== "sqlStateCode" || draft) &&
        (field !== "dateOfBirth" || !fixedDateOfBirth) &&
        (field !== "nccpa" || !fixedNccpa),
    );
    const found: Fixable[] = asks.filter(
      (field) => !String(values[field] ?? "").trim(),
    );
    const otherName = [
      values.otherFirstName,
      values.otherMiddleName,
      values.otherSuffix,
    ].some((part) => part.trim());
    if (!fixedOtherNames && otherName && !values.otherLastName.trim()) {
      found.push("otherLastName");
    }
    setMissing(ON_PAGE.filter((field) => found.includes(field)));
    if (found.length === 0) void save(values);
  };

  return (
    <FormProvider {...form}>
      <Form onSubmit={submit} large noValidate>
        <PageHeading title={t(asked ? "update.title" : "start.title")} />
        {missing.length > 0 && (
          <ErrorSummary
            heading={t("fix.continue")}
            items={missing.map((field) => ({
              id: DATES[field] ?? field,
              message: t(`fix.${field}`),
            }))}
          />
        )}
        {asked ? (
          <InformationRequest application={application} state={state} />
        ) : (
          <p className="usa-intro margin-top-0">{t("start.intro")}</p>
        )}
        {error && (
          <AlertBanner type="error" heading={t("errors.heading")}>
            {t(`errors.${error}`)}
          </AlertBanner>
        )}
        <p className="text-base">{t("required")}</p>
        {asked && (
          <>
            <Label htmlFor="responseNote" hint={t("common:optionalText")}>
              {t("update.reply", { state })}
            </Label>
            <div className="usa-hint" id="responseNoteHint">
              {t("update.replyHint", { state })}
            </div>
            <Textarea
              id="responseNote"
              aria-describedby="responseNoteHint"
              maxLength={4000}
              inputRef={reply.ref}
              name={reply.name}
              onChange={reply.onChange}
              onBlur={reply.onBlur}
            />
            <FilePickerField
              id="document"
              label={t("update.upload")}
              kind="information_response"
              hint={t("update.uploadHint", { state })}
              optional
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
            error={fix("residenceLine1")}
          />
          <TextField
            id="residenceLine2"
            label={t("address:fields.address.address2Title")}
            optional
          />
          <TextField
            id="residenceCity"
            label={t("start.city")}
            error={fix("residenceCity")}
          />
          <SelectField
            id="residenceRegion"
            label={t("address:fields.address.stateTitle")}
            options={states.map((s) => [s.code, s.name])}
            required
            error={fix("residenceRegion")}
          />
          <TextField
            id="residenceZip"
            label={t("address:fields.address.zipTitle")}
            error={fix("residenceZip")}
          />
        </Fieldset>
        <h2>{t("start.sqlHeading")}</h2>
        {draft ? (
          <SelectField
            id="sqlStateCode"
            label={t("start.state")}
            hint={t("start.stateHint")}
            options={joinable.map((s) => [s.code, s.name])}
            required
            error={fix("sqlStateCode")}
          />
        ) : (
          <>
            <p>{state}</p>
            <p>{t("update.anotherState")}</p>
          </>
        )}
        <h2>{t("start.licenseHeading")}</h2>
        <TextField
          id="licenseNumber"
          label={t("start.licenseNumber")}
          error={fix("licenseNumber")}
        />
        <DateQuestion
          id="licenseExpires"
          legend={t("start.licenseExpires")}
          error={fix("licenseExpires")}
        />
        {fixedDateOfBirth ? (
          <Fixed
            label={t("start.dateOfBirth")}
            value={formatDate(String(profile.date_of_birth))}
            verifiedBy={verifiedBy("date_of_birth")}
          />
        ) : (
          <DateQuestion
            id="dateOfBirth"
            legend={t("start.dateOfBirth")}
            error={fix("dateOfBirth")}
          />
        )}
        <h2>{t("start.detailsHeading")}</h2>
        {fixedOtherNames ? (
          profile.other_names.length > 0 && (
            <Fixed
              label={t("start.otherNames")}
              value={profile.other_names
                .map((n) =>
                  [n.first_name, n.middle_name, n.last_name, n.name_suffix]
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
              error={fix("otherLastName")}
            />
            <TextField
              id="otherSuffix"
              label={t("basic:fields.name.suffixTitle")}
              optional
            />
          </Fieldset>
        )}
        {fixedNccpa ? (
          <Fixed
            label={t("start.nccpa")}
            value={String(profile.nccpa_certification_number)}
            verifiedBy={verifiedBy("nccpa_certification_number")}
          />
        ) : (
          <TextField id="nccpa" label={t("start.nccpa")} error={fix("nccpa")} />
        )}
        <Button type="submit" className="margin-top-4">
          {t("start.continue")}
        </Button>
      </Form>
    </FormProvider>
  );
}

/** Before step 1: how joining works, and what to have ready. */
function Intro({ onStart }: { onStart: () => void }) {
  const { t } = useTranslation("application");
  const steps = ["step1", "step2", "step3", "step4"] as const;
  const ready = [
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
        {ready.map((item) => (
          <li key={item}>{t(`intro.${item}`)}</li>
        ))}
      </ul>
      <Button type="button" onClick={onStart}>
        {t("intro.start")}
      </Button>
    </>
  );
}

function StartPage() {
  const { t } = useTranslation("application");
  const router = useRouter();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [failed, setFailed] = useState(false);
  const [started, setStarted] = useState(false);

  useEffect(() => {
    let current = true;
    Promise.all([loadApplications(), loadProfile(), loadStates()])
      .then(async ([applications, profile, states]) => {
        if (applications.some((a) => a.status === "eligible")) {
          router.replace("/dashboard");
          return;
        }
        const application = openApplication(applications);
        if (
          !application &&
          applications.some((a) => a.status === "submitted")
        ) {
          router.replace("/application/received");
          return;
        }
        if (application) nameOfState(states, application.sql_state_code);
        Object.values(profile.verified).forEach((v) =>
          nameOfState(states, v.state_code),
        );
        const [upload] =
          application?.status === "info_requested"
            ? await loadUnattached()
            : [];
        if (current) {
          setLoaded({
            application,
            profile,
            states,
            upload: upload && { id: upload.id, fileName: upload.file_name },
          });
        }
      })
      .catch(() => {
        if (current) setFailed(true);
      });
    return () => {
      current = false;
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
