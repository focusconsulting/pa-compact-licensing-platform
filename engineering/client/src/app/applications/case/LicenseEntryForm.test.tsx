import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getCurrentSession } from "src/lib/auth";
import { errorResponse, successResponse } from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import LicenseEntryForm from "./LicenseEntryForm";

const SAVE_ROUTE = "PUT /api/states/KS/qualifying-licenses";

vi.mock("src/lib/auth");

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

/** Shows the form for license PA-000123, which Kansas has no record of, with `answer` as the API's reply to a save. */
function renderForm(
  answer: Response = successResponse({ created: true }, 200),
) {
  const onSaved = vi.fn();
  const fetchSpy = routeFetch({ [SAVE_ROUTE]: answer });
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

/** Enters a date in the three inputs whose IDs start with `id`. */
async function enterDate(
  container: HTMLElement,
  id: string,
  [month, day, year]: [string, string, string],
) {
  await userEvent.selectOptions(container.querySelector(`#${id}Month`)!, month);
  await userEvent.type(container.querySelector(`#${id}Day`)!, day);
  await userEvent.type(container.querySelector(`#${id}Year`)!, year);
}

/** The select for the license's status. "Status as of" has a select too, so this one is found by its exact label. */
const statusSelect = () =>
  screen.getByRole("combobox", { name: /^Status( \*)?$/ });

const save = () =>
  userEvent.click(screen.getByRole("button", { name: "Save license" }));

describe("the license entry form", () => {
  it("shows the number the PA gave as text that can't be changed, and starts with an active status and the license unrestricted", async () => {
    const { container } = renderForm();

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
    expect(statusSelect()).toHaveValue("active");
    expect(
      screen.getByRole("checkbox", {
        name: "The license is full and unrestricted",
      }),
    ).toBeChecked();
    await expectNoAxeViolations(container);
  });

  it("saves the license as entered, with no issue or expiration date when none is given, and tells the page", async () => {
    const { container, fetchSpy, onSaved } = renderForm();
    await enterDate(container, "licenseStatusEffectiveOn", ["07", "1", "2021"]);

    await save();

    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(await requestBodiesSentTo(fetchSpy, SAVE_ROUTE)).toEqual([
      {
        license_number: "PA-000123",
        state_reported_status: "active",
        status_effective_on: "2021-07-01",
        issued_on: null,
        expires_on: null,
        is_unrestricted: true,
      },
    ]);
  });

  it("saves the status, dates, and restriction the reviewer chose", async () => {
    const { container, fetchSpy, onSaved } = renderForm();
    await userEvent.selectOptions(statusSelect(), "lapsed");
    await enterDate(container, "licenseStatusEffectiveOn", [
      "01",
      "15",
      "2026",
    ]);
    await enterDate(container, "licenseIssuedOn", ["07", "1", "2021"]);
    await enterDate(container, "licenseExpiresOn", ["06", "30", "2027"]);
    await userEvent.click(
      screen.getByRole("checkbox", {
        name: "The license is full and unrestricted",
      }),
    );

    await save();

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
    const { fetchSpy, onSaved } = renderForm();

    await save();

    const summary = screen.getByRole("alert");
    expect(within(summary).getByRole("heading")).toHaveTextContent(
      "Complete these items to save the license:",
    );
    expect(
      within(summary)
        .getAllByRole("link")
        .map((link) => [link.textContent, link.getAttribute("href")]),
    ).toEqual([
      [
        "Enter the day the license got its status.",
        "#licenseStatusEffectiveOnMonth",
      ],
    ]);
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("asks for a real date, and saves nothing, when each date is a day that doesn't exist or has a two-digit year", async () => {
    const { container, fetchSpy, onSaved } = renderForm();
    await enterDate(container, "licenseStatusEffectiveOn", [
      "02",
      "31",
      "2021",
    ]);
    await enterDate(container, "licenseIssuedOn", ["07", "1", "21"]);
    await enterDate(container, "licenseExpiresOn", ["06", "31", "2027"]);

    await save();

    expect(
      within(screen.getByRole("alert"))
        .getAllByRole("link")
        .map((link) => [link.textContent, link.getAttribute("href")]),
    ).toEqual([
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
    const { container, fetchSpy, onSaved } = renderForm();
    await enterDate(container, "licenseStatusEffectiveOn", ["07", "1", "2021"]);
    await userEvent.selectOptions(
      container.querySelector("#licenseIssuedOnMonth")!,
      "07",
    );
    await userEvent.type(
      container.querySelector("#licenseExpiresOnYear")!,
      "2027",
    );

    await save();

    expect(
      within(screen.getByRole("alert"))
        .getAllByRole("link")
        .map((link) => link.getAttribute("href")),
    ).toEqual(["#licenseIssuedOnMonth", "#licenseExpiresOnMonth"]);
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
    const { container } = renderForm();
    let answer: (response: Response) => void = () => {};
    vi.mocked(globalThis.fetch).mockReturnValue(
      new Promise<Response>((resolve) => {
        answer = resolve;
      }),
    );
    await enterDate(container, "licenseStatusEffectiveOn", ["07", "1", "2021"]);

    await save();

    const saveButton = screen.getByRole("button", { name: "Save license" });
    await waitFor(() => expect(saveButton).toBeDisabled());

    answer(errorResponse("VALIDATION_ERROR", 422));
    await screen.findByText("The license was not saved");
    expect(saveButton).toBeEnabled();
  });

  it("says the license was not saved when the API refuses it", async () => {
    const { container, onSaved } = renderForm(
      errorResponse("VALIDATION_ERROR", 422),
    );
    await enterDate(container, "licenseStatusEffectiveOn", ["07", "1", "2021"]);

    await save();

    const refusal = await screen.findByRole("alert");
    expect(refusal).toHaveTextContent("The license was not saved");
    expect(refusal).toHaveTextContent(
      "Something went wrong. Check the dates and try again.",
    );
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("says something went wrong when the request never reaches the API", async () => {
    const { container } = renderForm();
    vi.mocked(globalThis.fetch).mockRejectedValue(new TypeError("offline"));
    await enterDate(container, "licenseStatusEffectiveOn", ["07", "1", "2021"]);

    await save();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Something went wrong. Check the dates and try again.",
    );
  });
});
