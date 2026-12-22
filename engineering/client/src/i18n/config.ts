import i18next from "i18next";
import { initReactI18next } from "react-i18next";
import common from "./en/common.json";
import basic from "./en/basic.json";
import address from "./en/address.json";
import date from "./en/date.json";
import country from "./en/country.json";
import status from "./en/status.json";
import shell from "./en/shell.json";
import application from "./en/application.json";
import verify from "./en/verify.json";
import home from "./en/home.json";
import login from "./en/login.json";
import dashboard from "./en/dashboard.json";
import settings from "./en/settings.json";
import review from "./en/review.json";
import privileges from "./en/privileges.json";
import profile from "./en/profile.json";

/** The translation file a key is looked up in when it names no file. */
export const defaultNS = "common";

// The translations are imported above, not fetched, so they are ready as soon as `init` returns.
void i18next.use(initReactI18next).init({
  lng: "en",
  resources: {
    en: {
      common,
      basic,
      address,
      date,
      country,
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
    },
  },
  defaultNS,
  // React already escapes the text it renders. Escaping it here as well would show "Kansas&#39;".
  interpolation: { escapeValue: false },
});

// Adds a `possessive` format for translations, used as {{state, possessive}}. It gives
// "Oklahoma's", and "Kansas'" for a name that ends in s.
i18next.services.formatter?.add("possessive", (value: string) =>
  value.endsWith("s") ? `${value}'` : `${value}'s`,
);

export default i18next;
