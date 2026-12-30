import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "src/lib/apiError";
import {
  applicationCaseHref,
  loadApplicationsToReview,
  loadDecidedApplications,
  recordDecision,
  requestInformation,
  saveLicense,
} from "src/lib/applicationReview";
import {
  APPLICATION_ID,
  errorResponse,
  successResponse,
} from "src/tests/application";
import {
  APPLICATION_ROW_WAITING_ON_THE_PA,
  makeApplicationRow,
  applicationListResponse,
} from "src/tests/applicationReview";
import { requestBodiesSentTo, routeFetch } from "src/tests/fetch";
import { answerCurrentSessionAsSignedIn } from "src/tests/signIn";

vi.mock("src/lib/auth");

beforeEach(() => {
  vi.clearAllMocks();
  answerCurrentSessionAsSignedIn();
});

describe("loading a state's applications", () => {
  it("returns the applications to review and how many the state has in all", async () => {
    routeFetch({
      "GET /api/states/KS/applications": applicationListResponse(
        [makeApplicationRow()],
        3,
      ),
    });

    expect(await loadApplicationsToReview("KS")).toEqual({
      rows: [makeApplicationRow()],
      total: 3,
    });
  });

  it("asks the API for the first 100 applications, the most the page shows", async () => {
    const fetchSpy = routeFetch({
      "GET /api/states/KS/applications": applicationListResponse([]),
    });

    await loadApplicationsToReview("KS");

    const request = fetchSpy.mock.calls[0][0] as Request;
    expect(new URL(request.url).search).toBe("?page_size=100");
  });

  it("returns the decided applications", async () => {
    const eligibleApplicationRow = makeApplicationRow({ status: "eligible" });
    routeFetch({
      "GET /api/states/KS/applications/decided": applicationListResponse([
        eligibleApplicationRow,
      ]),
    });

    expect(await loadDecidedApplications("KS")).toEqual({
      rows: [eligibleApplicationRow],
      total: 1,
    });
  });

  it("throws the API's error code when the API refuses", async () => {
    routeFetch({
      "GET /api/states/KS/applications": errorResponse("FORBIDDEN", 403),
    });

    await expect(loadApplicationsToReview("KS")).rejects.toEqual(
      new ApiError("FORBIDDEN", []),
    );
  });

  it("throws the HTTP status when the answer carries no error code", async () => {
    routeFetch({
      "GET /api/states/KS/applications": Response.json({}, { status: 502 }),
    });

    await expect(loadApplicationsToReview("KS")).rejects.toEqual(
      new ApiError("502", undefined),
    );
  });
});

describe("asking a PA for more information", () => {
  const REQUEST_ROUTE = `POST /api/states/KS/applications/${APPLICATION_ID}/information-requests`;

  it("sends the note to the API", async () => {
    const fetchSpy = routeFetch({
      [REQUEST_ROUTE]: successResponse(APPLICATION_ROW_WAITING_ON_THE_PA, 201),
    });

    await requestInformation(
      "KS",
      APPLICATION_ID,
      "Please send your transcript.",
    );

    expect(await requestBodiesSentTo(fetchSpy, REQUEST_ROUTE)).toEqual([
      { note: "Please send your transcript." },
    ]);
  });

  it("returns the application's row as the API answers it, now waiting on the PA", async () => {
    routeFetch({
      [REQUEST_ROUTE]: successResponse(APPLICATION_ROW_WAITING_ON_THE_PA, 201),
    });

    expect(
      await requestInformation(
        "KS",
        APPLICATION_ID,
        "Please send your transcript.",
      ),
    ).toEqual(APPLICATION_ROW_WAITING_ON_THE_PA);
  });
});

describe("recording a decision", () => {
  const DECISION_ROUTE = `POST /api/states/KS/applications/${APPLICATION_ID}/decision`;
  const eligibleApplicationRow = makeApplicationRow({ status: "eligible" });
  const eligibleDecision = {
    decision: "eligible" as const,
    background_check_completed_on: "2026-10-20",
    checked_license_and_requirements: true as const,
    denial_reason_code: null,
    document_ids: [],
  };

  it("sends the decision to the API", async () => {
    const fetchSpy = routeFetch({
      [DECISION_ROUTE]: successResponse(eligibleApplicationRow),
    });

    await recordDecision("KS", APPLICATION_ID, eligibleDecision);

    expect(await requestBodiesSentTo(fetchSpy, DECISION_ROUTE)).toEqual([
      eligibleDecision,
    ]);
  });

  it("returns the application's row as the API answers it, now decided", async () => {
    routeFetch({ [DECISION_ROUTE]: successResponse(eligibleApplicationRow) });

    expect(
      await recordDecision("KS", APPLICATION_ID, eligibleDecision),
    ).toEqual(eligibleApplicationRow);
  });
});

describe("saving a license a state's staff entered", () => {
  it("sends the license to the API, and returns that the API made a new record of it", async () => {
    const license = {
      license_number: "PA-000123",
      state_reported_status: "active" as const,
      status_effective_on: "2021-07-01",
      issued_on: null,
      expires_on: null,
      is_unrestricted: true,
    };
    const fetchSpy = routeFetch({
      "PUT /api/states/KS/qualifying-licenses": successResponse({
        created: true,
      }),
    });

    expect(await saveLicense("KS", license)).toEqual({ created: true });
    expect(
      await requestBodiesSentTo(
        fetchSpy,
        "PUT /api/states/KS/qualifying-licenses",
      ),
    ).toEqual([license]);
  });
});

describe("the address of an application's review page", () => {
  it("carries the application's ID as a query parameter", () => {
    expect(applicationCaseHref(APPLICATION_ID)).toBe(
      `/applications/case?id=${APPLICATION_ID}`,
    );
  });
});
