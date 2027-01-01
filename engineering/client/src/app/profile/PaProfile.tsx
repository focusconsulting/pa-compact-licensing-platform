import { useTranslation } from "react-i18next";

import SummaryRow from "src/app/profile/SummaryRow";
import profileText from "src/i18n/en/profile.json";
import {
  type QualifyingLicense,
  type State,
  nameOfState,
} from "src/lib/application";
import { formatDate } from "src/lib/dates";
import { type Profile, formatPhone } from "src/lib/profile";

/** The key, in the profile translation file, of the label of one detail. */
type DetailLabel = `fields.${keyof typeof profileText.fields}`;

/** Returns the `parts` that have a value, joined with `separator`, or null when none has. */
const joinPartsOrNull = (
  parts: (string | null | undefined)[],
  separator: string,
) => parts.filter(Boolean).join(separator) || null;

/**
 * Returns the details a state verifies and then only the state changes: each one's key in the profile's
 * `verified`, the key of its label, and its value as shown, or null when the PA hasn't entered it.
 */
function detailsOnlyTheStateChanges(
  profile: Profile,
  license: string | null,
): [string, DetailLabel, string | null][] {
  const otherNames = profile.other_names.map((name) =>
    joinPartsOrNull(
      [name.first_name, name.middle_name, name.last_name, name.name_suffix],
      " ",
    ),
  );
  const legalName = [
    profile.legal_first_name,
    profile.legal_middle_name,
    profile.legal_last_name,
    profile.name_suffix,
  ];
  const graduationYear = profile.pa_program_graduation_year;
  const certificationExpiresOn = profile.nccpa_certification_expires_on;
  return [
    ["legal_last_name", "fields.legalName", joinPartsOrNull(legalName, " ")],
    [
      "date_of_birth",
      "fields.dateOfBirth",
      profile.date_of_birth && formatDate(profile.date_of_birth),
    ],
    ["other_names", "fields.otherNames", joinPartsOrNull(otherNames, ", ")],
    ["license", "fields.license", license],
    ["pa_program_name", "fields.paProgram", profile.pa_program_name],
    [
      "pa_program_graduation_year",
      "fields.graduationYear",
      graduationYear == null ? null : String(graduationYear),
    ],
    [
      "nccpa_certification_number",
      "fields.nccpaNumber",
      profile.nccpa_certification_number,
    ],
    [
      "nccpa_certification_status",
      "fields.nccpaStatus",
      profile.nccpa_certification_status,
    ],
    [
      "nccpa_certification_expires_on",
      "fields.nccpaExpires",
      certificationExpiresOn && formatDate(certificationExpiresOn),
    ],
  ];
}

/** How the PA signs in: their email, password, and sign-in code, each with a link to change it. */
function SignInDetails({ profile }: { profile: Profile }) {
  const { t } = useTranslation("profile");
  return (
    <>
      <h2>{t("signIn.heading")}</h2>
      <dl>
        <SummaryRow
          label={t("signIn.email")}
          value={profile.email}
          hint={t("signIn.emailUse")}
          linkHref="/profile/email"
          linkLabel={t("change")}
        />
        <SummaryRow
          label={t("signIn.password")}
          value={t("signIn.passwordValue")}
          linkHref="/profile/password"
          linkLabel={t("change")}
        />
        <SummaryRow
          label={t("signIn.code")}
          value={t("signIn.codeValue")}
          linkHref="/cant-get-a-code"
          linkLabel={t("signIn.lostCode")}
        />
      </dl>
    </>
  );
}

/** The contact details the PA changes themselves: their primary residence address and phone. */
function ContactDetails({ profile }: { profile: Profile }) {
  const { t } = useTranslation("profile");
  const { residence, phone } = profile;
  const address = residence && (
    <>
      <span className="display-block">{residence.line1}</span>
      <span className="display-block">{residence.line2}</span>
      {joinPartsOrNull([residence.city, residence.region], ", ")}{" "}
      {residence.postal_code}
    </>
  );
  return (
    <>
      <h2>{t("contact.heading")}</h2>
      <dl>
        <SummaryRow
          label={t("contact.address")}
          value={address || t("contact.notEntered")}
          linkHref="/profile/address"
          linkLabel={t("change")}
        />
        <SummaryRow
          label={t("contact.phone")}
          value={phone ? formatPhone(phone) : t("contact.notEntered")}
          linkHref="/profile/phone"
          linkLabel={t("change")}
        />
      </dl>
      {/* Rule 3 §3.4(a)(3): a change of primary residence address is reported within 30 days. */}
      <p>{t("contact.moving")}</p>
    </>
  );
}

/**
 * The details a state has verified, which only that state changes, under a heading with the date
 * of the latest verification. The license is the one the state verified when it decided the PA
 * eligible.
 */
function VerifiedDetails({
  profile,
  license,
  states,
}: {
  profile: Profile;
  license: QualifyingLicense | null;
  states: State[];
}) {
  const { t } = useTranslation("profile");
  const verified: Profile["verified"] = { ...profile.verified };
  let licenseValue = null;
  if (license?.verified_at) {
    licenseValue = `${nameOfState(states, license.state_code)}, ${license.license_number}`;
    verified.license = {
      state_code: license.state_code,
      verified_at: license.verified_at,
      pa_can_change: false,
    };
  }
  const details = detailsOnlyTheStateChanges(profile, licenseValue).filter(
    ([field, , value]) => value && field in verified,
  );
  if (details.length === 0) return null;
  const verifyingStateName = nameOfState(
    states,
    verified[details[0][0]].state_code,
  );
  const lastVerifiedAt = details
    .map(([field]) => verified[field].verified_at)
    .reduce((latest, at) => (at > latest ? at : latest));
  return (
    <>
      <h2>
        {t("verified.heading", {
          state: verifyingStateName,
          date: formatDate(lastVerifiedAt),
        })}
      </h2>
      <dl>
        {details.map(([field, label, value]) => (
          <SummaryRow key={field} label={t(label)} value={value} />
        ))}
      </dl>
      <p>{t("verified.changeWithState", { state: verifyingStateName })}</p>
    </>
  );
}

/**
 * A PA's profile: how they sign in, the contact details they change themselves, the details their
 * state of qualifying license verified, and how to change that state.
 */
export default function PaProfile({
  profile,
  license,
  states,
}: {
  profile: Profile;
  license: QualifyingLicense | null;
  states: State[];
}) {
  const { t } = useTranslation("profile");
  return (
    <>
      <SignInDetails profile={profile} />
      <ContactDetails profile={profile} />
      <VerifiedDetails profile={profile} license={license} states={states} />
      {/* The text shows `{data system email}` as written: the Commission has not named the address. */}
      <p>{t("changeStateOfQualifyingLicense")}</p>
    </>
  );
}
