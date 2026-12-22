// Every translation file, so that TypeScript can check the keys passed to i18next (see `i18next.d.ts`).
import common from "../i18n/en/common.json";
import basic from "../i18n/en/basic.json";
import address from "../i18n/en/address.json";
import countries from "../i18n/en/countries.json";
import country from "../i18n/en/country.json";
import date from "../i18n/en/date.json";
import status from "../i18n/en/status.json";
import shell from "../i18n/en/shell.json";
import application from "../i18n/en/application.json";
import verify from "../i18n/en/verify.json";
import home from "../i18n/en/home.json";
import login from "../i18n/en/login.json";
import dashboard from "../i18n/en/dashboard.json";
import settings from "../i18n/en/settings.json";
import review from "../i18n/en/review.json";
import privileges from "../i18n/en/privileges.json";
import profile from "../i18n/en/profile.json";

const resources = {
  common,
  basic,
  address,
  countries,
  country,
  date,
  status,
  shell,
  application,
  verify,
  home,
  login,
  dashboard,
  settings,
  review,
  privileges,
  profile,
} as const;

export default resources;
