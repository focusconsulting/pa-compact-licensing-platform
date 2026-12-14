import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";

import { useForm, useFormContext } from "react-hook-form";

import FormStep from "./FormStep";
import { expectNoAxeViolations } from "../tests/axe";

describe("FormStep component", () => {
  it("renders children", () => {
    render(
      <FormStep>
        <p>Step content</p>
      </FormStep>,
    );
    expect(screen.getByText("Step content")).toBeInTheDocument();
  });

  it("renders title when provided", () => {
    render(
      <FormStep title="Step Title">
        <p>Content</p>
      </FormStep>,
    );
    expect(
      screen.getByRole("heading", { name: "Step Title" }),
    ).toBeInTheDocument();
  });

  it("renders required marker by default", () => {
    render(
      <FormStep>
        <p>Content</p>
      </FormStep>,
    );
    expect(screen.getByText(/Required fields are marked/)).toBeInTheDocument();
  });

  it("hides required marker when noRequiredMarker is true", () => {
    render(
      <FormStep noRequiredMarker>
        <p>Content</p>
      </FormStep>,
    );
    expect(
      screen.queryByText(/Required fields are marked/),
    ).not.toBeInTheDocument();
  });

  it("renders submit button with default text", () => {
    render(
      <FormStep>
        <p>Content</p>
      </FormStep>,
    );
    expect(
      screen.getByRole("button", { name: /Save and Continue/ }),
    ).toBeInTheDocument();
  });

  it("renders submit button with custom title", () => {
    render(
      <FormStep submitTitle="Finish">
        <p>Content</p>
      </FormStep>,
    );
    expect(screen.getByRole("button", { name: "Finish" })).toBeInTheDocument();
  });

  it("renders back button when onBack is provided", () => {
    render(
      <FormStep onBack={() => {}}>
        <p>Content</p>
      </FormStep>,
    );
    expect(screen.getByRole("button", { name: /Back/ })).toBeInTheDocument();
  });

  it("does not render back button when onBack is not provided", () => {
    render(
      <FormStep>
        <p>Content</p>
      </FormStep>,
    );
    expect(
      screen.queryByRole("button", { name: /Back/ }),
    ).not.toBeInTheDocument();
  });

  it("calls onSubmit when form is submitted", async () => {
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

  it("calls onBack when back button is clicked", async () => {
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

  it("has no axe violations", async () => {
    const { container } = render(
      <FormStep title="Your details" onBack={vi.fn()}>
        <p>Step content</p>
      </FormStep>,
    );
    await expectNoAxeViolations(container);
  });
});
