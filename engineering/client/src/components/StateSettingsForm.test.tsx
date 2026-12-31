import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { errorSummaryLinks } from "src/tests/application";
import { makeStateStatus, makeStateSettings } from "src/tests/settings";
import StateSettingsForm from "./StateSettingsForm";

const getTextboxByName = (name: string | RegExp) =>
  screen.getByRole("textbox", { name });

/** Clears the text box named `name` and types `text` into it; an empty `text` leaves it empty. */
async function replaceTextboxText(name: string | RegExp, text: string) {
  await userEvent.clear(getTextboxByName(name));
  if (text) await userEvent.type(getTextboxByName(name), text);
}

const pressSaveChanges = () =>
  userEvent.click(screen.getByRole("button", { name: "Save changes" }));

/** What the form sends to save Kansas's settings, from `makeStateSettings()`, when nothing is changed. */
const UNCHANGED_KANSAS_SETTINGS_UPDATE = {
  privilege_fee_cents: 10000,
  jurisprudence_requirement: "attestation",
  supervision_agreement_requirement: "none",
  prescriptive_authority_requirement: "none",
  other_compliance_requirement: "none",
  practice_requirements_url: "https://ks.example/pa-practice",
  applications_emails: ["licensing@ks.example"],
  privileges_emails: ["privileges@ks.example"],
  discipline_emails: ["enforcement@ks.example"],
  administrator: {
    name: "Kai Kansas",
    email: "kai@ks.example",
    phone: "555-0100",
  },
};

describe("a state's settings, as its administrator sees them", () => {
  it("shows the state's fee, requirements, link, and contact", async () => {
    const { container } = render(
      <StateSettingsForm settings={makeStateSettings()} onSave={vi.fn()} />,
    );

    expect(
      screen.getByRole("heading", { level: 1, name: "Kansas settings" }),
    ).toBeInTheDocument();
    expect(
      getTextboxByName(/^Fee for a Compact Privilege in Kansas/),
    ).toHaveValue("100.00");
    expect(
      within(
        screen.getByRole("group", { name: "Jurisprudence requirement" }),
      ).getByRole("radio", { name: "A checkbox to confirm it" }),
    ).toBeChecked();
    expect(
      getTextboxByName("Link to Kansas' practice requirements"),
    ).toHaveValue("https://ks.example/pa-practice");
    expect(getTextboxByName("Name")).toHaveValue("Kai Kansas");
    await expectNoAxeViolations(container);
  });

  it("says that the state is live and can be a state of qualifying license, when both are so", () => {
    render(
      <StateSettingsForm
        settings={makeStateSettings({
          status: makeStateStatus({
            is_live: true,
            can_be_qualifying_license_state: true,
          }),
        })}
        onSave={vi.fn()}
      />,
    );

    expect(
      screen.getByText("Live: yes. PAs can choose Kansas."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Can be a state of qualifying license: yes."),
    ).toBeInTheDocument();
  });

  it("says only the Commission can change the state's status in the compact, and has no Member since date to edit", () => {
    render(
      <StateSettingsForm settings={makeStateSettings()} onSave={vi.fn()} />,
    );

    expect(
      screen.getByText("Only the Commission can change these."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Member since" })).toBeNull();
  });

  it.each([
    [
      "that it can't be a state of qualifying license",
      "it has no note saying why",
      {
        is_live: false,
        can_be_qualifying_license_state: false,
        can_be_qualifying_license_state_note: null,
      },
      "Can be a state of qualifying license: no.",
    ],
    [
      "that it can't yet be a state of qualifying license, with the note",
      "it has a note saying why",
      {
        is_live: false,
        can_be_qualifying_license_state: false,
        can_be_qualifying_license_state_note: "background check not in place",
      },
      "Can be a state of qualifying license: not yet, background check not in place.",
    ],
  ])(
    "says PAs can't choose the state, and %s, when the state is not live and %s",
    (_whatItSays, _caseName, statusOverrides, qualifyingLicenseLine) => {
      render(
        <StateSettingsForm
          settings={makeStateSettings({
            status: makeStateStatus(statusOverrides),
          })}
          onSave={vi.fn()}
        />,
      );

      expect(
        screen.getByText("Live: no. PAs can't choose Kansas yet."),
      ).toBeInTheDocument();
      expect(screen.getByText(qualifyingLicenseLine)).toBeInTheDocument();
    },
  );

  it("calls onSave with the fee, requirement, link, emails, and contact as changed", async () => {
    const onSave = vi.fn().mockResolvedValue(makeStateSettings());
    render(
      <StateSettingsForm settings={makeStateSettings()} onSave={onSave} />,
    );

    await replaceTextboxText(
      /^Fee for a Compact Privilege in Kansas/,
      "125.50",
    );
    await userEvent.click(
      within(
        screen.getByRole("group", {
          name: "Supervision or collaboration agreement with a physician",
        }),
      ).getByRole("radio", { name: "A document upload" }),
    );
    await replaceTextboxText("Link to Kansas' practice requirements", "");
    await replaceTextboxText(
      "Compact Privilege applications for Kansas",
      "a@ks.example, b@ks.example",
    );
    await replaceTextboxText("Name", "");
    await replaceTextboxText("Email address", "");
    await replaceTextboxText("Phone", "");
    await pressSaveChanges();

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({
        privilege_fee_cents: 12550,
        jurisprudence_requirement: "attestation",
        supervision_agreement_requirement: "proof_upload",
        prescriptive_authority_requirement: "none",
        other_compliance_requirement: "none",
        practice_requirements_url: null,
        applications_emails: ["licensing@ks.example"],
        privileges_emails: ["a@ks.example", "b@ks.example"],
        discipline_emails: ["enforcement@ks.example"],
        administrator: null,
      }),
    );
  });

  it("shows the fee the API kept, not the fee typed, once the save ends", async () => {
    const onSave = vi
      .fn()
      .mockResolvedValue(makeStateSettings({ privilege_fee_cents: 12550 }));
    render(
      <StateSettingsForm settings={makeStateSettings()} onSave={onSave} />,
    );

    await replaceTextboxText(/^Fee for a Compact Privilege in Kansas/, "125.5");
    await pressSaveChanges();

    await waitFor(() =>
      expect(
        getTextboxByName(/^Fee for a Compact Privilege in Kansas/),
      ).toHaveValue("125.50"),
    );
  });

  it("says the changes are saved, and moves keyboard focus to that message, once the save ends", async () => {
    render(
      <StateSettingsForm
        settings={makeStateSettings()}
        onSave={vi.fn().mockResolvedValue(makeStateSettings())}
      />,
    );

    await pressSaveChanges();

    expect(await screen.findByText("Your changes are saved.")).toBeVisible();
    await waitFor(() =>
      expect(document.activeElement).toContainElement(
        screen.getByText("Your changes are saved."),
      ),
    );
  });

  it("saves the contact with a null phone when the phone is cleared", async () => {
    const onSave = vi.fn().mockResolvedValue(makeStateSettings());
    render(
      <StateSettingsForm settings={makeStateSettings()} onSave={onSave} />,
    );

    await replaceTextboxText("Phone", "");
    await pressSaveChanges();

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({
        ...UNCHANGED_KANSAS_SETTINGS_UPDATE,
        administrator: {
          name: "Kai Kansas",
          email: "kai@ks.example",
          phone: null,
        },
      }),
    );
  });

  it("lists every field to fix, and saves nothing, when the fee, link, emails and contact are not valid", async () => {
    const onSave = vi.fn();
    render(
      <StateSettingsForm
        settings={makeStateSettings({ privilege_fee_cents: null })}
        onSave={onSave}
      />,
    );

    await replaceTextboxText(
      "Link to Kansas' practice requirements",
      "http://ks.example",
    );
    await replaceTextboxText(
      "Applications for PA Compact eligibility from PAs licensed in Kansas",
      "licensing",
    );
    await replaceTextboxText("Compact Privilege applications for Kansas", "x");
    await replaceTextboxText(
      "Adverse actions and existence of significant investigative information",
      "y",
    );
    await replaceTextboxText("Name", "");
    await pressSaveChanges();

    expect(await errorSummaryLinks("Fix these to save:")).toEqual([
      "Enter the fee in dollars, up to 100000.00, such as 100.00.",
      "Enter a link that starts with https://.",
      "Check the email addresses for applications for PA Compact eligibility.",
      "Check the email addresses for Compact Privilege applications.",
      "Check the email addresses for adverse actions and significant investigative information.",
      "Enter the contact's name, or clear the contact's email address and phone.",
    ]);
    expect(onSave).not.toHaveBeenCalled();
  });

  it.each([
    [
      "empty",
      "",
      "Enter the contact's email address, or clear the contact's name.",
    ],
    [
      "not an email address",
      "kai",
      "Enter the contact's email address in the format name@example.org.",
    ],
  ])(
    "asks for the contact's email address when it is %s",
    async (_caseName, email, messageSayingWhatToFix) => {
      render(
        <StateSettingsForm settings={makeStateSettings()} onSave={vi.fn()} />,
      );

      await replaceTextboxText("Email address", email);
      await pressSaveChanges();

      expect(await errorSummaryLinks("Fix these to save:")).toEqual([
        messageSayingWhatToFix,
      ]);
    },
  );

  it("asks for the contact's name rather than drop a phone number given without one", async () => {
    const onSave = vi.fn();
    render(
      <StateSettingsForm settings={makeStateSettings()} onSave={onSave} />,
    );

    await replaceTextboxText("Name", "");
    await replaceTextboxText("Email address", "");
    await pressSaveChanges();

    expect(await errorSummaryLinks("Fix these to save:")).toEqual([
      "Enter the contact's name, or clear the contact's email address and phone.",
    ]);
    expect(onSave).not.toHaveBeenCalled();
  });

  it("calls onSave once, and disables its fields, when Save changes is pressed twice before the first save ends", async () => {
    let finishSave: (
      saved: ReturnType<typeof makeStateSettings>,
    ) => void = () => {};
    const onSave = vi.fn(
      () =>
        new Promise<ReturnType<typeof makeStateSettings>>((resolve) => {
          finishSave = resolve;
        }),
    );
    render(
      <StateSettingsForm settings={makeStateSettings()} onSave={onSave} />,
    );

    await pressSaveChanges();
    await pressSaveChanges();

    expect(onSave).toHaveBeenCalledTimes(1);
    expect(getTextboxByName("Name")).toBeDisabled();
    finishSave(makeStateSettings());
    expect(await screen.findByText("Your changes are saved.")).toBeVisible();
    expect(getTextboxByName("Name")).toBeEnabled();
  });

  it("says the changes couldn't be saved when the save fails", async () => {
    render(
      <StateSettingsForm
        settings={makeStateSettings()}
        onSave={vi.fn().mockRejectedValue(new Error("422"))}
      />,
    );

    await pressSaveChanges();

    expect(
      await screen.findByText(
        "Your changes couldn't be saved. Check them and try again.",
      ),
    ).toBeVisible();
  });
});

describe("a state's settings, as the Commission sees them", () => {
  it("saves that the state can be a state of qualifying license, with a null note, when the Commission ticks that box and clears the note", async () => {
    const onSave = vi.fn().mockResolvedValue(makeStateSettings());
    const { container } = render(
      <StateSettingsForm
        isCommissionView
        settings={makeStateSettings({
          status: makeStateStatus({
            member_effective_on: "2026-01-01",
            is_live: false,
            can_be_qualifying_license_state: false,
            can_be_qualifying_license_state_note:
              "background check not in place",
          }),
        })}
        onSave={onSave}
      />,
    );

    expect(
      screen.queryByText("Only the Commission can change these."),
    ).toBeNull();
    await userEvent.click(
      screen.getByRole("checkbox", {
        name: /Kansas can be a state of qualifying license/,
      }),
    );
    await replaceTextboxText(/^Why not yet/, "");
    await pressSaveChanges();

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({
        ...UNCHANGED_KANSAS_SETTINGS_UPDATE,
        member_effective_on: "2026-01-01",
        can_be_qualifying_license_state: true,
        can_be_qualifying_license_state_note: null,
      }),
    );
    await expectNoAxeViolations(container);
  });

  it("saves a null fee when the Commission leaves the state's fee empty", async () => {
    const onSave = vi.fn().mockResolvedValue(makeStateSettings());
    render(
      <StateSettingsForm
        isCommissionView
        settings={makeStateSettings({
          privilege_fee_cents: null,
          status: makeStateStatus({ member_effective_on: "2026-01-01" }),
        })}
        onSave={onSave}
      />,
    );

    await pressSaveChanges();

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({
        ...UNCHANGED_KANSAS_SETTINGS_UPDATE,
        privilege_fee_cents: null,
        member_effective_on: "2026-01-01",
        can_be_qualifying_license_state: true,
        can_be_qualifying_license_state_note: null,
      }),
    );
  });

  it("saves the note saying why when the state can't yet be a state of qualifying license", async () => {
    const onSave = vi.fn().mockResolvedValue(makeStateSettings());
    render(
      <StateSettingsForm
        isCommissionView
        settings={makeStateSettings({
          status: makeStateStatus({
            member_effective_on: "2026-01-01",
            is_live: false,
            can_be_qualifying_license_state: false,
          }),
        })}
        onSave={onSave}
      />,
    );

    await replaceTextboxText(/^Why not yet/, "background check not in place");
    await pressSaveChanges();

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({
        ...UNCHANGED_KANSAS_SETTINGS_UPDATE,
        member_effective_on: "2026-01-01",
        can_be_qualifying_license_state: false,
        can_be_qualifying_license_state_note: "background check not in place",
      }),
    );
  });

  // An empty Member since date means the state is no longer a member, so a date that is only
  // partly filled in, or is not a real date, must be refused and not saved as empty.
  it.each([
    ["only part of it", "", "2026"],
    ["a day that doesn't exist", "31", "2026"],
    ["a day no month has", "99", "2026"],
    ["a two-digit year", "1", "26"],
  ])(
    "refuses a membership date with %s rather than end the membership",
    async (_caseName, day, year) => {
      const onSave = vi.fn();
      render(
        <StateSettingsForm
          isCommissionView
          settings={makeStateSettings()}
          onSave={onSave}
        />,
      );
      const memberSinceGroup = within(
        screen.getByRole("group", { name: "Member since" }),
      );
      await userEvent.selectOptions(
        memberSinceGroup.getByRole("combobox"),
        "02",
      );
      const [dayField, yearField] = memberSinceGroup.getAllByRole("textbox");
      await userEvent.clear(dayField);
      if (day) await userEvent.type(dayField, day);
      await userEvent.clear(yearField);
      await userEvent.type(yearField, year);
      await pressSaveChanges();

      expect(await errorSummaryLinks("Fix these to save:")).toEqual([
        "Enter the whole date the state became a member, or leave all of it empty.",
      ]);
      expect(onSave).not.toHaveBeenCalled();
    },
  );

  it("requires the fee of a state's administrator, and lets the Commission leave the fee and the membership date empty", () => {
    const { unmount } = render(
      <StateSettingsForm settings={makeStateSettings()} onSave={vi.fn()} />,
    );
    expect(
      getTextboxByName(/^Fee for a Compact Privilege in Kansas/),
    ).toBeRequired();
    unmount();

    render(
      <StateSettingsForm
        isCommissionView
        settings={makeStateSettings()}
        onSave={vi.fn()}
      />,
    );

    expect(
      getTextboxByName(/^Fee for a Compact Privilege in Kansas/),
    ).not.toBeRequired();
    const memberSinceGroup = within(
      screen.getByRole("group", { name: "Member since" }),
    );
    memberSinceGroup
      .getAllByRole("textbox")
      .forEach((dayOrYearField) => expect(dayOrYearField).not.toBeRequired());
  });
});
