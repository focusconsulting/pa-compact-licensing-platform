import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import {
  enterDateInFields,
  getErrorSummaryLinksWithTargets,
} from "src/tests/page";
import { answerCurrentSessionAsSignedIn } from "src/tests/signIn";
import LicenseEntryForm from "./LicenseEntryForm";

const SAVE_ROUTE = "PUT /api/states/KS/qualifying-licenses";

vi.mock("src/lib/auth");

beforeEach(() => {
  vi.clearAllMocks();
  answerCurrentSessionAsSignedIn();
});

/** Shows the form for license PA-000123, which Kansas has no record of, with `saveResponse` as the API's reply to a save. */
function renderLicenseEntryForm(
  saveResponse: Response = successResponse({ created: true }, 200),
) {
  const onSaved = vi.fn();
  const fetchSpy = routeFetch({ [SAVE_ROUTE]: saveResponse });
  const view = render(
    <LicenseEntryForm
      licenseNumber="PA-000123"
      stateCode="KS"
      stateName="Kansas"
      onSaved={onSaved}
    />,
  );
  return { ...view, fetchSpy, onSaved };
}

/** The select for the license's status. "Status as of" has a select too, so this one is found by its exact label. */
const getLicenseStatusSelect = () =>
  screen.getByRole("combobox", { name: /^Status( \*)?$/ });

const pressSaveLicense = () =>
  userEvent.click(screen.getByRole("button", { name: "Save license" }));

describe("the license entry form", () => {
  it("shows the license number the PA gave as text that can't be changed", async () => {
    const { container } = renderLicenseEntryForm();

    expect(container.querySelector("#licenseNumber")).toHaveTextContent(
      "PA-000123",
    );
    expect(
      screen.queryByRole("textbox", { name: /License number/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "The number the PA gave. If it looks wrong, ask the PA for more information.",
      ),
    ).toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("starts with an active status and the license marked full and unrestricted", () => {
    renderLicenseEntryForm();

    expect(getLicenseStatusSelect()).toHaveValue("active");
    expect(
      screen.getByRole("checkbox", {
        name: "The license is full and unrestricted",
      }),
    ).toBeChecked();
  });

  it("saves the license with a null issue date and expiration date when neither is entered", async () => {
    const { container, fetchSpy } = renderLicenseEntryForm();
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "07",
      "1",
      "2021",
    ]);

    await pressSaveLicense();

    await waitFor(async () =>
      expect(await requestBodiesSentTo(fetchSpy, SAVE_ROUTE)).toEqual([
        {
          license_number: "PA-000123",
          state_reported_status: "active",
          status_effective_on: "2021-07-01",
          issued_on: null,
          expires_on: null,
          is_unrestricted: true,
        },
      ]),
    );
  });

  it("calls onSaved once the license is saved, so the page can load the application again", async () => {
    const { container, onSaved } = renderLicenseEntryForm();
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "07",
      "1",
      "2021",
    ]);

    await pressSaveLicense();

    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  });

  it("saves the status, dates, and restriction the reviewer chose", async () => {
    const { container, fetchSpy, onSaved } = renderLicenseEntryForm();
    await userEvent.selectOptions(getLicenseStatusSelect(), "lapsed");
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "01",
      "15",
      "2026",
    ]);
    await enterDateInFields(container, "licenseIssuedOn", ["07", "1", "2021"]);
    await enterDateInFields(container, "licenseExpiresOn", [
      "06",
      "30",
      "2027",
    ]);
    await userEvent.click(
      screen.getByRole("checkbox", {
        name: "The license is full and unrestricted",
      }),
    );

    await pressSaveLicense();

    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, SAVE_ROUTE)).toEqual([
      {
        license_number: "PA-000123",
        state_reported_status: "lapsed",
        status_effective_on: "2026-01-15",
        issued_on: "2021-07-01",
        expires_on: "2027-06-30",
        is_unrestricted: false,
      },
    ]);
  });

  it("asks for the status date, and saves nothing, when it is empty", async () => {
    const { fetchSpy, onSaved } = renderLicenseEntryForm();

    await pressSaveLicense();

    expect(
      within(screen.getByRole("alert")).getByRole("heading"),
    ).toHaveTextContent("Complete these items to save the license:");
    expect(getErrorSummaryLinksWithTargets()).toEqual([
      [
        "Enter the day the license got its status.",
        "#licenseStatusEffectiveOnMonth",
      ],
    ]);
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("asks for a real date, and saves nothing, when each date is a day that doesn't exist or has a two-digit year", async () => {
    const { container, fetchSpy, onSaved } = renderLicenseEntryForm();
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "02",
      "31",
      "2021",
    ]);
    await enterDateInFields(container, "licenseIssuedOn", ["07", "1", "21"]);
    await enterDateInFields(container, "licenseExpiresOn", [
      "06",
      "31",
      "2027",
    ]);

    await pressSaveLicense();

    expect(getErrorSummaryLinksWithTargets()).toEqual([
      [
        "Enter a real date for the day the license got its status, with a four-digit year.",
        "#licenseStatusEffectiveOnMonth",
      ],
      [
        "Enter the issue date as a real month, day, and four-digit year, or leave all three empty.",
        "#licenseIssuedOnMonth",
      ],
      [
        "Enter the expiration date as a real month, day, and four-digit year, or leave all three empty.",
        "#licenseExpiresOnMonth",
      ],
    ]);
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("asks for the whole date, and saves nothing, when an issue or expiration date is partly filled in", async () => {
    const { container, fetchSpy, onSaved } = renderLicenseEntryForm();
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "07",
      "1",
      "2021",
    ]);
    await userEvent.selectOptions(
      container.querySelector("#licenseIssuedOnMonth")!,
      "07",
    );
    await userEvent.type(
      container.querySelector("#licenseExpiresOnYear")!,
      "2027",
    );

    await pressSaveLicense();

    expect(getErrorSummaryLinksWithTargets()).toEqual([
      [
        "Enter the issue date as a real month, day, and four-digit year, or leave all three empty.",
        "#licenseIssuedOnMonth",
      ],
      [
        "Enter the expiration date as a real month, day, and four-digit year, or leave all three empty.",
        "#licenseExpiresOnMonth",
      ],
    ]);
    expect(
      screen.getByText(
        "Enter the issue date as a real month, day, and four-digit year, or leave all three empty.",
        { selector: ".usa-error-message" },
      ),
    ).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("does not let staff save the license again while the first save is being sent", async () => {
    const { container } = renderLicenseEntryForm();
    let resolveSaveRequest: (response: Response) => void = () => {};
    vi.mocked(globalThis.fetch).mockReturnValue(
      new Promise<Response>((resolve) => {
        resolveSaveRequest = resolve;
      }),
    );
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "07",
      "1",
      "2021",
    ]);

    await pressSaveLicense();

    const saveButton = screen.getByRole("button", { name: "Save license" });
    await waitFor(() => expect(saveButton).toBeDisabled());

    resolveSaveRequest(errorResponse("VALIDATION_ERROR", 422));
    await screen.findByText("The license was not saved");
    expect(saveButton).toBeEnabled();
  });

  it("says the license was not saved when the API refuses it", async () => {
    const { container, onSaved } = renderLicenseEntryForm(
      errorResponse("VALIDATION_ERROR", 422),
    );
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "07",
      "1",
      "2021",
    ]);

    await pressSaveLicense();

    const refusal = await screen.findByRole("alert");
    expect(refusal).toHaveTextContent("The license was not saved");
    expect(refusal).toHaveTextContent(
      "Something went wrong. Check the dates and try again.",
    );
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("says something went wrong when the request never reaches the API", async () => {
    const { container } = renderLicenseEntryForm();
    vi.mocked(globalThis.fetch).mockRejectedValue(new TypeError("offline"));
    await enterDateInFields(container, "licenseStatusEffectiveOn", [
      "07",
      "1",
      "2021",
    ]);

    await pressSaveLicense();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Something went wrong. Check the dates and try again.",
    );
  });
});
