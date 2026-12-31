import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  APPLICATION_ID,
  ATTESTATIONS,
  STATES,
  errorResponse,
  makeApplication,
  successResponse,
} from "src/tests/application";
import { expectNoAxeViolations } from "src/tests/axe";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import {
  letAnsweredRequestsFinish,
  makePendingResponse,
} from "src/tests/pendingResponse";
import { signInWithEmail } from "src/tests/signIn";
import Page from "./page";

vi.mock("src/lib/auth");
vi.mock("src/contexts/AuthContext");
const push = vi.fn();
const replace = vi.fn();
// The same object each render, as Next.js gives, so the page loads once. A test that needs the
// page to load a second time replaces it.
let router = { push, replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const ACCEPT_STATEMENT_ROUTE = `POST /api/me/applications/${APPLICATION_ID}/attestations`;
const SUBMIT_APPLICATION_ROUTE = `POST /api/me/applications/${APPLICATION_ID}/submit`;
const KANSAS_BACKGROUND_CHECK_STATEMENT =
  "To join the PA Compact, submit to a criminal background check, including fingerprints, through Kansas' process within 60 days of applying.";

beforeEach(() => {
  vi.clearAllMocks();
  signInWithEmail("pa@example.com");
});

/** Answers the page's requests for a PA with a draft application, unless `overrides` says otherwise. */
function routeStatementsPageRequests(
  overrides: Parameters<typeof routeFetch>[0] = {},
) {
  return routeFetch({
    "GET /api/me/applications": successResponse([makeApplication()]),
    "GET /api/public/attestations": successResponse(ATTESTATIONS),
    "GET /api/public/states": successResponse(STATES),
    [ACCEPT_STATEMENT_ROUTE]: successResponse(makeApplication(), 201),
    [SUBMIT_APPLICATION_ROUTE]: successResponse(
      makeApplication({ status: "submitted" }),
    ),
    ...overrides,
  });
}

/** Checks the checkbox labelled `name`, unless it is already checked. */
async function checkBoxLabelled(name: string) {
  const box = await screen.findByRole("checkbox", { name });
  if (!(box as HTMLInputElement).checked) await userEvent.click(box);
}

/** Checks the three statements the page shows and types the PA's name to sign. */
async function checkEveryStatementAndSign() {
  await checkBoxLabelled("I hold a current NCCPA certification.");
  await checkBoxLabelled("I understand");
  await checkBoxLabelled(
    "I swear that the information in this application is true and accurate.",
  );
  await userEvent.type(
    screen.getByRole("textbox", { name: "Type your full legal name *" }),
    "Jordan Alex Sample",
  );
}

describe("the application's statements and submit step", () => {
  it("accepts each statement, then submits with the typed name, when every box is checked", async () => {
    const fetchSpy = routeStatementsPageRequests();
    const { container } = render(<Page />);

    expect(
      await screen.findByText(
        "To join the PA Compact, submit to a criminal background check, including fingerprints, through Kansas' process within 60 days of applying.",
      ),
    ).toBeInTheDocument();
    await checkEveryStatementAndSign();
    await userEvent.click(
      screen.getByRole("button", { name: "Submit application" }),
    );

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/application/received"),
    );
    // The statements are accepted in parallel, so they are sorted before comparing.
    const accepted = await requestBodiesSentTo(
      fetchSpy,
      ACCEPT_STATEMENT_ROUTE,
    );
    expect(accepted.sort((a, b) => a.code.localeCompare(b.code))).toEqual([
      { code: "background_check", version: 1 },
      { code: "nccpa_current", version: 1 },
      { code: "truthfulness", version: 2 },
    ]);
    expect(
      await requestBodiesSentTo(fetchSpy, SUBMIT_APPLICATION_ROUTE),
    ).toEqual([{ sworn: true, sworn_name: "Jordan Alex Sample" }]);
    await expectNoAxeViolations(container);
  });

  // The PA accepted version 1 of the sworn statement, and the current version is 2.
  it("pre-checks a statement already accepted at its current version, and sends only the others", async () => {
    const fetchSpy = routeStatementsPageRequests({
      "GET /api/me/applications": successResponse([
        makeApplication({
          attestations: [
            {
              code: "nccpa_current",
              version: 1,
              accepted_at: "2026-11-12T15:00:00Z",
            },
            {
              code: "truthfulness",
              version: 1,
              accepted_at: "2026-11-12T15:00:00Z",
            },
          ],
        }),
      ]),
    });
    render(<Page />);

    expect(
      await screen.findByRole("checkbox", {
        name: "I hold a current NCCPA certification.",
      }),
    ).toBeChecked();
    expect(
      screen.getByRole("checkbox", {
        name: "I swear that the information in this application is true and accurate.",
      }),
    ).not.toBeChecked();
    await checkEveryStatementAndSign();
    await userEvent.click(
      screen.getByRole("button", { name: "Submit application" }),
    );

    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(
      (await requestBodiesSentTo(fetchSpy, ACCEPT_STATEMENT_ROUTE))
        .map((body) => body.code)
        .sort(),
    ).toEqual(["background_check", "truthfulness"]);
  });

  it("says the application cannot be loaded when its state is not listed", async () => {
    routeStatementsPageRequests({
      "GET /api/public/states": successResponse([]),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  it("does not submit when no statement is checked", async () => {
    const fetchSpy = routeStatementsPageRequests();
    render(<Page />);
    await userEvent.type(
      await screen.findByRole("textbox", {
        name: "Type your full legal name *",
      }),
      "Jordan Alex Sample",
    );

    await userEvent.click(
      screen.getByRole("button", { name: "Submit application" }),
    );

    expect(
      await requestBodiesSentTo(fetchSpy, SUBMIT_APPLICATION_ROUTE),
    ).toEqual([]);
  });

  it("loads the statements again, with the reworded one unchecked, when submit answers ATTESTATIONS_OUT_OF_DATE", async () => {
    routeStatementsPageRequests({
      [SUBMIT_APPLICATION_ROUTE]: errorResponse(
        "ATTESTATIONS_OUT_OF_DATE",
        409,
        ["nccpa_current"],
      ),
      "GET /api/public/attestations": [
        successResponse(ATTESTATIONS),
        successResponse([
          { ...ATTESTATIONS[0], version: 2, text: "Reworded." },
          ...ATTESTATIONS.slice(1),
        ]),
      ],
    });
    render(<Page />);
    await checkEveryStatementAndSign();

    await userEvent.click(
      screen.getByRole("button", { name: "Submit application" }),
    );

    expect(
      await screen.findByRole("checkbox", { name: "Reworded." }),
    ).not.toBeChecked();
    expect(push).not.toHaveBeenCalled();
  });

  it.each([
    [
      "STATE_NOT_LIVE",
      "That state isn't taking applications. Choose another state.",
    ],
    ["INVALID_TRANSITION", "We couldn't save your answers. Try again."],
  ])("says what went wrong when submit answers %s", async (code, message) => {
    routeStatementsPageRequests({
      [SUBMIT_APPLICATION_ROUTE]: errorResponse(code),
    });
    render(<Page />);
    await checkEveryStatementAndSign();

    await userEvent.click(
      screen.getByRole("button", { name: "Submit application" }),
    );

    expect(await screen.findByText(message)).toBeInTheDocument();
  });

  it("says the answers were not saved when the network fails", async () => {
    routeStatementsPageRequests();
    render(<Page />);
    await checkEveryStatementAndSign();
    vi.mocked(globalThis.fetch).mockRejectedValue(new TypeError("offline"));

    await userEvent.click(
      screen.getByRole("button", { name: "Submit application" }),
    );

    expect(
      await screen.findByText("We couldn't save your answers. Try again."),
    ).toBeInTheDocument();
  });

  it("links Back to the first step", async () => {
    routeStatementsPageRequests();
    render(<Page />);

    expect(await screen.findByRole("link", { name: "Back" })).toHaveAttribute(
      "href",
      "/application",
    );
  });

  it("sends a PA with no open application to the first step", async () => {
    routeStatementsPageRequests({
      "GET /api/me/applications": successResponse([]),
    });
    render(<Page />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/application"));
  });

  it("leaves out the background check and sworn statement sections when the API lists no statement for them", async () => {
    routeStatementsPageRequests({
      "GET /api/public/attestations": successResponse([ATTESTATIONS[0]]),
    });
    render(<Page />);

    expect(
      await screen.findByRole("heading", { name: "Statements" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Background check" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Sworn statement" }),
    ).not.toBeInTheDocument();
  });

  it("says the application cannot be loaded when the statements request answers 404", async () => {
    routeStatementsPageRequests({
      "GET /api/public/attestations": errorResponse("NOT_FOUND", 404),
    });
    render(<Page />);

    expect(
      await screen.findByText(
        "We couldn't load your application. Try again later.",
      ),
    ).toBeInTheDocument();
  });

  // Protects against an earlier load, answered late, replacing what a later load showed.
  it.each([
    [
      "is answered with an application to Oklahoma",
      successResponse([makeApplication({ sql_state_code: "OK" })]),
    ],
    ["fails", errorResponse("NOT_FOUND", 404)],
  ])(
    "keeps showing the second load's statements for Kansas, with no error, when the first load %s after it",
    async (_howTheFirstLoadEnds, firstLoadAnswer) => {
      const firstLoad = makePendingResponse();
      routeStatementsPageRequests({
        "GET /api/me/applications": [
          firstLoad.waitForAnswer,
          successResponse([makeApplication()]),
        ],
      });
      const { rerender } = render(<Page />);
      router = { push, replace };
      rerender(<Page />);
      await screen.findByText(KANSAS_BACKGROUND_CHECK_STATEMENT);

      firstLoad.answerWith(firstLoadAnswer);
      await letAnsweredRequestsFinish();

      expect(
        screen.getByText(KANSAS_BACKGROUND_CHECK_STATEMENT),
      ).toBeInTheDocument();
      expect(
        screen.queryByText(
          "We couldn't load your application. Try again later.",
        ),
      ).toBeNull();
    },
  );
});
