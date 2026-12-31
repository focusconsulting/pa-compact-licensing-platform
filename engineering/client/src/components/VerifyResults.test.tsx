import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import { HOLDER_ID, makeHolderSummary } from "src/tests/verification";
import VerifyResults from "./VerifyResults";

const NAME_SEARCH = { first_name: "Jordan", last_name: "Sample" };
const JORDAN_SAMPLE_JR_ID = "0d1f5c2a-7b3e-4a6d-8c9f-1e2a3b4c5d6e";

describe("the results of a public search for a PA", () => {
  it("lists each PA with their states, linked to their page", async () => {
    const { container } = render(
      <VerifyResults
        search={NAME_SEARCH}
        holders={[
          makeHolderSummary(),
          makeHolderSummary({
            id: JORDAN_SAMPLE_JR_ID,
            name_suffix: "Jr.",
            privilege_states: [],
          }),
        ]}
        page={{ number: 1, size: 25, total: 2 }}
        onPage={vi.fn()}
      />,
    );

    expect(
      screen.getByRole("heading", { level: 2, name: "Results (2)" }),
    ).toBeInTheDocument();
    const [, first, second] = screen.getAllByRole("row");
    expect(
      within(first).getByRole("link", { name: "Jordan Sample" }),
    ).toHaveAttribute(
      "href",
      `/verify/practitioner?id=${HOLDER_ID}&first_name=Jordan&last_name=Sample`,
    );
    expect(within(first).getByText("Kansas")).toBeInTheDocument();
    expect(within(first).getByText("Oklahoma, Missouri")).toBeInTheDocument();
    expect(
      within(second).getByRole("link", { name: "Jordan Sample Jr." }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).toBeNull();
    await expectNoAxeViolations(container);
  });

  it("says no PA has the name searched for when a name search finds no one", async () => {
    const { container } = render(
      <VerifyResults
        search={{ first_name: "Jordan", last_name: "Sampel" }}
        holders={[]}
        page={{ number: 1, size: 25, total: 0 }}
        onPage={vi.fn()}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "Results (0)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/No PA with a Compact Privilege is named Jordan Sampel/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    await expectNoAxeViolations(container);
  });

  it("says no privilege has the number searched for when a number search finds none", () => {
    render(
      <VerifyResults
        search={{ privilege_number: "PA-OK-999999" }}
        holders={[]}
        page={{ number: 1, size: 25, total: 0 }}
        onPage={vi.fn()}
      />,
    );

    expect(
      screen.getByText(/No Compact Privilege has the number PA-OK-999999/),
    ).toBeInTheDocument();
  });

  it("adds the page number to each PA's link on a page after the first", () => {
    render(
      <VerifyResults
        search={NAME_SEARCH}
        holders={[makeHolderSummary()]}
        page={{ number: 2, size: 25, total: 60 }}
        onPage={vi.fn()}
      />,
    );

    expect(screen.getByRole("link", { name: "Jordan Sample" })).toHaveAttribute(
      "href",
      `/verify/practitioner?id=${HOLDER_ID}&first_name=Jordan&last_name=Sample&page=2`,
    );
  });

  it("calls onPage with the next, previous, and first page when their buttons are clicked on page 2", async () => {
    const onPage = vi.fn();
    const { container } = render(
      <VerifyResults
        search={NAME_SEARCH}
        holders={[makeHolderSummary()]}
        page={{ number: 2, size: 25, total: 60 }}
        onPage={onPage}
      />,
    );

    const pages = screen.getByRole("navigation", { name: "Pages of results" });
    await userEvent.click(within(pages).getByRole("button", { name: /Next/ }));
    await userEvent.click(
      within(pages).getByRole("button", { name: /Previous/ }),
    );
    await userEvent.click(
      within(pages).getByRole("button", { name: "Page 1" }),
    );

    expect(onPage.mock.calls).toEqual([[3], [1], [1]]);
    await expectNoAxeViolations(container);
  });
});
