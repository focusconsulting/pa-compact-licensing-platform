import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { errorSummaryLinks } from "src/tests/application";
import { standing, stateSettings } from "src/tests/settings";
import StateSettingsForm from "./StateSettingsForm";

const field = (name: string | RegExp) => screen.getByRole("textbox", { name });

async function replace(name: string | RegExp, text: string) {
  await userEvent.clear(field(name));
  if (text) await userEvent.type(field(name), text);
}

const save = () =>
  userEvent.click(screen.getByRole("button", { name: "Save changes" }));

describe("a state's settings, as its administrator sees them", () => {
  it("shows the state's settings and its standing, which it can't change", async () => {
    const { container } = render(
      <StateSettingsForm settings={stateSettings()} onSave={vi.fn()} />,
    );

    expect(
      screen.getByRole("heading", { level: 1, name: "Kansas settings" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Live: yes. PAs can choose Kansas."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Can be a state of qualifying license: yes."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Only the Commission can change these."),
    ).toBeInTheDocument();
    expect(field(/^Fee for a Compact Privilege in Kansas/)).toHaveValue(
      "100.00",
    );
    expect(
      within(
        screen.getByRole("group", { name: "Jurisprudence requirement" }),
      ).getByRole("radio", { name: "A checkbox to confirm it" }),
    ).toBeChecked();
    expect(field("Link to Kansas' practice requirements")).toHaveValue(
      "https://ks.example/pa-practice",
    );
    expect(field("Name")).toHaveValue("Kai Kansas");
    expect(screen.queryByRole("group", { name: "Member since" })).toBeNull();
    await expectNoAxeViolations(container);
  });

  it.each([
    [
      { is_live: false, can_be_sql: false },
      "Live: no. PAs can't choose Kansas yet.",
      "Can be a state of qualifying license: no.",
    ],
    [
      {
        is_live: false,
        can_be_sql: false,
        can_be_sql_note: "background check not in place",
      },
      "Live: no. PAs can't choose Kansas yet.",
      "Can be a state of qualifying license: not yet, background check not in place.",
    ],
  ])("says what PAs can do in the state", (status, live, sql) => {
    render(
      <StateSettingsForm
        settings={stateSettings({ status: standing(status) })}
        onSave={vi.fn()}
      />,
    );

    expect(screen.getByText(live)).toBeInTheDocument();
    expect(screen.getByText(sql)).toBeInTheDocument();
  });

  it("saves the form and shows what the API kept", async () => {
    const onSave = vi
      .fn()
      .mockResolvedValue(
        stateSettings({ privilege_fee_cents: 12550, administrator: null }),
      );
    render(<StateSettingsForm settings={stateSettings()} onSave={onSave} />);

    await replace(/^Fee for a Compact Privilege in Kansas/, "125.50");
    await userEvent.click(
      screen.getAllByRole("radio", { name: "A document upload" })[1],
    );
    await replace("Link to Kansas' practice requirements", "");
    await replace(
      "Compact Privilege applications for Kansas",
      "a@ks.example, b@ks.example",
    );
    await replace("Name", "");
    await replace("Email address", "");
    await replace("Phone", "");
    await save();

    expect(await screen.findByText("Your changes are saved.")).toBeVisible();
    await waitFor(() =>
      expect(document.activeElement).toContainElement(
        screen.getByText("Your changes are saved."),
      ),
    );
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
    });
    expect(field(/^Fee for a Compact Privilege in Kansas/)).toHaveValue(
      "125.50",
    );
  });

  it("sends a contact with no phone as none", async () => {
    const onSave = vi.fn().mockResolvedValue(stateSettings());
    render(<StateSettingsForm settings={stateSettings()} onSave={onSave} />);

    await replace("Phone", "");
    await save();

    await waitFor(() =>
      expect(onSave.mock.calls[0][0].administrator).toEqual({
        name: "Kai Kansas",
        email: "kai@ks.example",
        phone: null,
      }),
    );
  });

  it("lists what to fix, and saves nothing until it's fixed", async () => {
    const onSave = vi.fn();
    render(
      <StateSettingsForm
        settings={stateSettings({ privilege_fee_cents: null })}
        onSave={onSave}
      />,
    );

    await replace("Link to Kansas' practice requirements", "http://ks.example");
    await replace(
      "Applications for PA Compact eligibility from PAs licensed in Kansas",
      "licensing",
    );
    await replace("Compact Privilege applications for Kansas", "x");
    await replace(
      "Adverse actions and existence of significant investigative information",
      "y",
    );
    await replace("Name", "");
    await save();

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
    ["", "Enter the contact's email address, or clear the contact's name."],
    [
      "kai",
      "Enter the contact's email address in the format name@example.org.",
    ],
  ])("asks for a contact's email address it can use", async (email, fix) => {
    render(<StateSettingsForm settings={stateSettings()} onSave={vi.fn()} />);

    await replace("Email address", email);
    await save();

    expect(await errorSummaryLinks("Fix these to save:")).toEqual([fix]);
  });

  it("asks for the contact's name rather than drop a phone number given without one", async () => {
    const onSave = vi.fn();
    render(<StateSettingsForm settings={stateSettings()} onSave={onSave} />);

    await replace("Name", "");
    await replace("Email address", "");
    await save();

    expect(await errorSummaryLinks("Fix these to save:")).toEqual([
      "Enter the contact's name, or clear the contact's email address and phone.",
    ]);
    expect(onSave).not.toHaveBeenCalled();
  });

  it("can't be changed or sent again while a save is running", async () => {
    let finishSave: (
      saved: ReturnType<typeof stateSettings>,
    ) => void = () => {};
    const onSave = vi.fn(
      () =>
        new Promise<ReturnType<typeof stateSettings>>((resolve) => {
          finishSave = resolve;
        }),
    );
    render(<StateSettingsForm settings={stateSettings()} onSave={onSave} />);

    await save();
    await save();

    expect(onSave).toHaveBeenCalledTimes(1);
    expect(field("Name")).toBeDisabled();
    finishSave(stateSettings());
    expect(await screen.findByText("Your changes are saved.")).toBeVisible();
    expect(field("Name")).toBeEnabled();
  });

  it("says when the changes couldn't be saved", async () => {
    render(
      <StateSettingsForm
        settings={stateSettings()}
        onSave={vi.fn().mockRejectedValue(new Error("422"))}
      />,
    );

    await save();

    expect(
      await screen.findByText(
        "Your changes couldn't be saved. Check them and try again.",
      ),
    ).toBeVisible();
  });
});

describe("a state's settings, as the Commission sees them", () => {
  it("lets the Commission change the state's standing, and leave the fee empty", async () => {
    const onSave = vi.fn().mockResolvedValue(stateSettings());
    const { container } = render(
      <StateSettingsForm
        commission
        settings={stateSettings({
          privilege_fee_cents: null,
          status: standing({
            is_live: false,
            can_be_sql: false,
            can_be_sql_note: "background check not in place",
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
    await replace(/^Why not yet/, "");
    await save();

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith(
        expect.objectContaining({
          privilege_fee_cents: null,
          member_effective_on: "2026-01-01",
          can_be_sql: true,
          can_be_sql_note: null,
        }),
      ),
    );
    await expectNoAxeViolations(container);
  });

  it("keeps the note when the state can't yet be a state of qualifying license", async () => {
    const onSave = vi.fn().mockResolvedValue(stateSettings());
    render(
      <StateSettingsForm
        commission
        settings={stateSettings({
          status: standing({ is_live: false, can_be_sql: false }),
        })}
        onSave={onSave}
      />,
    );

    await replace(/^Why not yet/, "background check not in place");
    await save();

    await waitFor(() =>
      expect(onSave.mock.calls[0][0].can_be_sql_note).toBe(
        "background check not in place",
      ),
    );
  });

  it.each([
    ["only part of it", "", "2026"],
    ["a day that doesn't exist", "31", "2026"],
    ["a day no month has", "99", "2026"],
    ["a two-digit year", "1", "26"],
  ])(
    "refuses a membership date with %s rather than end the membership",
    async (_case, day, year) => {
      const onSave = vi.fn();
      render(
        <StateSettingsForm
          commission
          settings={stateSettings()}
          onSave={onSave}
        />,
      );
      const since = within(screen.getByRole("group", { name: "Member since" }));
      await userEvent.selectOptions(since.getByRole("combobox"), "02");
      const [dayField, yearField] = since.getAllByRole("textbox");
      await userEvent.clear(dayField);
      if (day) await userEvent.type(dayField, day);
      await userEvent.clear(yearField);
      await userEvent.type(yearField, year);
      await save();

      expect(await errorSummaryLinks("Fix these to save:")).toEqual([
        "Enter the whole date the state became a member, or leave all of it empty.",
      ]);
      expect(onSave).not.toHaveBeenCalled();
    },
  );

  it("marks the fee and the membership date as ones the Commission may leave empty", () => {
    render(
      <StateSettingsForm
        commission
        settings={stateSettings()}
        onSave={vi.fn()}
      />,
    );

    expect(field(/^Fee for a Compact Privilege in Kansas/)).not.toBeRequired();
    const since = within(screen.getByRole("group", { name: "Member since" }));
    since
      .getAllByRole("textbox")
      .forEach((part) => expect(part).not.toBeRequired());
  });
});
