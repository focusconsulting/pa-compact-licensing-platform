import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { useTranslation } from "react-i18next";
import i18n from "src/i18n/config";
import I18nProvider from "./I18nProvider";

function ShowLanguageAndInitialised() {
  const { i18n: active } = useTranslation();
  return <p>{`${active.language}:${String(active.isInitialized)}`}</p>;
}

describe("the provider of translations", () => {
  it("gives its children translations that are initialised in English", () => {
    render(
      <I18nProvider>
        <ShowLanguageAndInitialised />
      </I18nProvider>,
    );

    expect(screen.getByText("en:true")).toBeInTheDocument();
    expect(i18n.isInitialized).toBe(true);
  });
});
