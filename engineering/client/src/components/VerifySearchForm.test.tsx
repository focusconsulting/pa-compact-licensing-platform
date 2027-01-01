import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { expectNoAxeViolations } from "src/tests/axe";
import VerifySearchForm from "./VerifySearchForm";

const getSearchButton = () => screen.getByRole("button", { name: "Search" });

describe("the public search form for a PA", () => {
  it("searches by both names, without the spaces around them", async () => {
    const onSearch = vi.fn();
    const { container } = render(<VerifySearchForm onSearch={onSearch} />);

    expect(screen.getByRole("radio", { name: "Name" })).toBeChecked();
    await userEvent.type(
      screen.getByRole("textbox", { name: /First name/ }),
      " Jordan ",
    );
    await userEvent.type(
      screen.getByRole("textbox", { name: /Last name/ }),
      "Sample",
    );
    await userEvent.click(getSearchButton());

    expect(onSearch).toHaveBeenCalledWith({
      first_name: "Jordan",
      last_name: "Sample",
    });
    await expectNoAxeViolations(container);
  });

  it("does not search when the last name is missing", async () => {
    const onSearch = vi.fn();
    render(<VerifySearchForm onSearch={onSearch} />);

    await userEvent.type(
      screen.getByRole("textbox", { name: /First name/ }),
      "Jordan",
    );
    await userEvent.click(getSearchButton());

    expect(onSearch).not.toHaveBeenCalled();
  });

  it("searches by a Compact Privilege number alone", async () => {
    const onSearch = vi.fn();
    const { container } = render(<VerifySearchForm onSearch={onSearch} />);

    await userEvent.click(
      screen.getByRole("radio", { name: "Compact Privilege number" }),
    );
    expect(screen.queryByRole("textbox", { name: /Last name/ })).toBeNull();
    await userEvent.type(
      screen.getByRole("textbox", { name: /Compact Privilege number/ }),
      "pa-ok-000001 ",
    );
    await userEvent.click(getSearchButton());

    expect(onSearch).toHaveBeenCalledWith({ privilege_number: "pa-ok-000001" });
    await expectNoAxeViolations(container);
  });

  it("shows the name inputs and calls onSwitch when the search is switched back to Name", async () => {
    const onSwitch = vi.fn();
    render(
      <VerifySearchForm
        search={{ privilege_number: "PA-OK-000001" }}
        onSearch={vi.fn()}
        onSwitch={onSwitch}
      />,
    );

    await userEvent.click(screen.getByRole("radio", { name: "Name" }));

    expect(
      screen.getByRole("textbox", { name: /First name/ }),
    ).toBeInTheDocument();
    expect(onSwitch).toHaveBeenCalledOnce();
  });

  it("fills the form with the search it is given, by name or by number", () => {
    const { unmount } = render(
      <VerifySearchForm
        search={{ first_name: "Jordan", last_name: "Sample" }}
        onSearch={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("textbox", { name: /First name/ }),
    ).toHaveDisplayValue("Jordan");
    expect(
      screen.getByRole("textbox", { name: /Last name/ }),
    ).toHaveDisplayValue("Sample");
    unmount();

    render(
      <VerifySearchForm
        search={{ privilege_number: "PA-OK-000001" }}
        onSearch={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("radio", { name: "Compact Privilege number" }),
    ).toBeChecked();
    expect(
      screen.getByRole("textbox", { name: /Compact Privilege number/ }),
    ).toHaveDisplayValue("PA-OK-000001");
  });
});
