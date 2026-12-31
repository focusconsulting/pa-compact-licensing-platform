import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";

import { useForm, useFormContext } from "react-hook-form";

import FormStep from "./FormStep";
import { expectNoAxeViolations } from "../tests/axe";

describe("one step of a form", () => {
  it("shows the content it is given", () => {
    render(
      <FormStep>
        <p>Step content</p>
      </FormStep>,
    );
    expect(screen.getByText("Step content")).toBeInTheDocument();
  });

  it("shows the title when given one", () => {
    render(
      <FormStep title="Step Title">
        <p>Content</p>
      </FormStep>,
    );
    expect(
      screen.getByRole("heading", { name: "Step Title" }),
    ).toBeInTheDocument();
  });

  it("says which fields are required when not told otherwise", () => {
    render(
      <FormStep>
        <p>Content</p>
      </FormStep>,
    );
    expect(screen.getByText(/Required fields are marked/)).toBeInTheDocument();
  });

  it("does not say which fields are required when noRequiredMarker is true", () => {
    render(
      <FormStep noRequiredMarker>
        <p>Content</p>
      </FormStep>,
    );
    expect(
      screen.queryByText(/Required fields are marked/),
    ).not.toBeInTheDocument();
  });

  it('labels the submit button "Save and Continue" when given no label', () => {
    render(
      <FormStep>
        <p>Content</p>
      </FormStep>,
    );
    expect(
      screen.getByRole("button", { name: /Save and Continue/ }),
    ).toBeInTheDocument();
  });

  it("labels the submit button with the label it is given", () => {
    render(
      <FormStep submitTitle="Finish">
        <p>Content</p>
      </FormStep>,
    );
    expect(screen.getByRole("button", { name: "Finish" })).toBeInTheDocument();
  });

  it("shows a Back button when given onBack", () => {
    render(
      <FormStep onBack={() => {}}>
        <p>Content</p>
      </FormStep>,
    );
    expect(screen.getByRole("button", { name: /Back/ })).toBeInTheDocument();
  });

  it("shows no Back button when given no onBack", () => {
    render(
      <FormStep>
        <p>Content</p>
      </FormStep>,
    );
    expect(
      screen.queryByRole("button", { name: /Back/ }),
    ).not.toBeInTheDocument();
  });

  it("calls onSubmit when the form is submitted", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(
      <FormStep onSubmit={onSubmit}>
        <p>Content</p>
      </FormStep>,
    );
    await user.click(screen.getByRole("button", { name: /Save and Continue/ }));
    expect(onSubmit).toHaveBeenCalled();
  });

  it("shows a spinner, described for screen readers, once the form is submitted", async () => {
    const user = userEvent.setup();
    render(
      <FormStep>
        <p>Content</p>
      </FormStep>,
    );

    await user.click(screen.getByRole("button", { name: /Save and Continue/ }));

    expect(
      screen.getByAltText("A spinner indicating the form is being submitted"),
    ).toBeInTheDocument();
  });

  it("leaves the submit to the browser, and shows no spinner, when given noPreventDefault and noSpinner", () => {
    render(
      <FormStep noSpinner noPreventDefault>
        <p>Content</p>
      </FormStep>,
    );
    const form = document.getElementById("form")!;
    const event = new Event("submit", { bubbles: true, cancelable: true });

    form.dispatchEvent(event);

    expect(event.defaultPrevented).toBe(false);
    expect(
      screen.queryByAltText(/spinner indicating the form is being submitted/),
    ).not.toBeInTheDocument();
  });

  it("calls onBack when the Back button is clicked", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    render(
      <FormStep onBack={onBack}>
        <p>Content</p>
      </FormStep>,
    );
    await user.click(screen.getByRole("button", { name: /Back/ }));
    expect(onBack).toHaveBeenCalled();
  });

  it("provides the form to its children when given one", () => {
    function ShowNameFromForm() {
      return <p>{useFormContext().getValues("name") as string}</p>;
    }
    function FormStepWithForm() {
      const form = useForm({ defaultValues: { name: "Ada" } });
      return (
        <FormStep form={form}>
          <ShowNameFromForm />
        </FormStep>
      );
    }

    render(<FormStepWithForm />);

    expect(screen.getByText("Ada")).toBeInTheDocument();
  });

  it("has no accessibility errors", async () => {
    const { container } = render(
      <FormStep title="Your details" onBack={vi.fn()}>
        <p>Step content</p>
      </FormStep>,
    );
    await expectNoAxeViolations(container);
  });
});
