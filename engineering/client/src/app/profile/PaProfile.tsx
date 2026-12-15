import { useTranslation } from "react-i18next";

import SummaryRow from "src/app/profile/SummaryRow";
import profileText from "src/i18n/en/profile.json";
import { type State, nameOfState } from "src/lib/application";
import { formatDate } from "src/lib/dates";
import { type Profile, formatPhone } from "src/lib/profile";

type DetailLabel = `fields.${keyof typeof profileText.fields}`;

const joinParts = (parts: (string | null | undefined)[], separator: string) =>
  parts.filter(Boolean).join(separator) || null;

/**
 * The details a state verifies and then only the state changes: each one's key in the profile's
 * `verified`, the key of its label, and its value as shown, or null when the PA hasn't entered it.
 */
function detailsOnlyTheStateChanges(
  profile: Profile,
): [string, DetailLabel, string | null][] {
  const otherNames = profile.other_names.map((name) =>
    joinParts(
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
  const year = profile.pa_program_graduation_year;
  const expires = profile.nccpa_certification_expires_on;
  return [
    ["legal_last_name", "fields.legalName", joinParts(legalName, " ")],
    [
      "date_of_birth",
      "fields.dateOfBirth",
      profile.date_of_birth && formatDate(profile.date_of_birth),
    ],
    ["other_names", "fields.otherNames", joinParts(otherNames, ", ")],
    ["pa_program_name", "fields.paProgram", profile.pa_program_name],
    [
      "pa_program_graduation_year",
      "fields.graduationYear",
      year == null ? null : String(year),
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
      expires && formatDate(expires),
    ],
  ];
}

function SigningIn({ profile }: { profile: Profile }) {
  const { t } = useTranslation("profile");
  return (
    <>
      <h2>{t("signIn.heading")}</h2>
      <dl>
        <SummaryRow label={t("signIn.email")} value={profile.email} />
        <SummaryRow
          label={t("signIn.password")}
          value={t("signIn.passwordValue")}
        />
        <SummaryRow label={t("signIn.code")} value={t("signIn.codeValue")} />
      </dl>
    </>
  );
}

function ContactDetails({ profile }: { profile: Profile }) {
  const { t } = useTranslation("profile");
  const { residence, phone } = profile;
  const address = residence && (
    <>
      <span className="display-block">{residence.line1}</span>
      <span className="display-block">{residence.line2}</span>
      {joinParts([residence.city, residence.region], ", ")}{" "}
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
        />
        <SummaryRow
          label={t("contact.phone")}
          value={phone ? formatPhone(phone) : t("contact.notEntered")}
        />
      </dl>
      {/* Rule 3 §3.4(a)(3): a change of primary residence address is reported within 30 days. */}
      <p>{t("contact.moving")}</p>
    </>
  );
}

/** The details a state has verified, which only that state changes, each with when it was verified. */
function VerifiedDetails({
  profile,
  states,
}: {
  profile: Profile;
  states: State[];
}) {
  const { t } = useTranslation("profile");
  const { verified } = profile;
  const details = detailsOnlyTheStateChanges(profile).filter(
    ([field, , value]) => value && field in verified,
  );
  if (details.length === 0) return null;
  const state = nameOfState(states, verified[details[0][0]].state_code);
  return (
    <>
      <h2>{t("verified.heading", { state })}</h2>
      <dl>
        {details.map(([field, label, value]) => (
          <SummaryRow
            key={field}
            label={t(label)}
            value={value}
            hint={t("verified.on", {
              date: formatDate(verified[field].verified_at),
            })}
          />
        ))}
      </dl>
      <p>{t("verified.changeWithState", { state })}</p>
    </>
  );
}

/**
 * A PA's profile: how they sign in, the contact details they change themselves, the details their
 * state of qualifying license verified, and how to change that state.
 */
export default function PaProfile({
  profile,
  states,
}: {
  profile: Profile;
  states: State[];
}) {
  const { t } = useTranslation("profile");
  return (
    <>
      <SigningIn profile={profile} />
      <ContactDetails profile={profile} />
      <VerifiedDetails profile={profile} states={states} />
      <h2>{t("sql.heading")}</h2>
      <p>{t("sql.change")}</p>
    </>
  );
}
