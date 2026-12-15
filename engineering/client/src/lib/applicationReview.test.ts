import type { CognitoUserSession } from "amazon-cognito-identity-js";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "src/lib/apiError";
import {
  caseHref,
  loadApplicationsToReview,
  loadDecidedApplications,
  recordDecision,
  requestInformation,
  saveLicense,
} from "src/lib/applicationReview";
import { getCurrentSession } from "src/lib/auth";
import { errorResponse, successResponse } from "src/tests/application";
import {
  WAITING_ON_THE_PA,
  applicationRow,
  listResponse,
} from "src/tests/applicationReview";
import { routeFetch } from "src/tests/fetch";

vi.mock("src/lib/auth");

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getCurrentSession).mockResolvedValue({
    getIdToken: () => ({ getJwtToken: () => "valid-token" }),
  } as CognitoUserSession);
});

describe("loading a state's applications", () => {
  it("returns the applications to review and how many the state has in all", async () => {
    const fetchSpy = routeFetch({
      "GET /api/states/KS/applications": listResponse([applicationRow()], 3),
    });

    expect(await loadApplicationsToReview("KS")).toEqual({
      rows: [applicationRow()],
      total: 3,
    });
    const request = fetchSpy.mock.calls[0][0] as Request;
    expect(new URL(request.url).search).toBe("?page_size=100");
  });

  it("returns the decided applications", async () => {
    const eligible = applicationRow({ status: "eligible" });
    routeFetch({
      "GET /api/states/KS/applications/decided": listResponse([eligible]),
    });

    expect(await loadDecidedApplications("KS")).toEqual({
      rows: [eligible],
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
  it("sends the note and returns the application as the lists now show it", async () => {
    const fetchSpy = routeFetch({
      "POST /api/states/KS/applications/3d7e2a91/information-requests":
        successResponse(WAITING_ON_THE_PA, 201),
    });

    expect(
      await requestInformation(
        "KS",
        "3d7e2a91",
        "Please send your transcript.",
      ),
    ).toEqual(WAITING_ON_THE_PA);
    const request = fetchSpy.mock.calls[0][0] as Request;
    expect(await request.json()).toEqual({
      note: "Please send your transcript.",
    });
  });
});

describe("recording a decision", () => {
  it("sends the decision and returns the application as the lists now show it", async () => {
    const eligible = applicationRow({ status: "eligible" });
    const body = {
      decision: "eligible" as const,
      background_check_completed_on: "2026-10-20",
      checked_license_and_requirements: true as const,
      denial_reason_code: null,
      document_ids: [],
    };
    const fetchSpy = routeFetch({
      "POST /api/states/KS/applications/3d7e2a91/decision":
        successResponse(eligible),
    });

    expect(await recordDecision("KS", "3d7e2a91", body)).toEqual(eligible);
    const request = fetchSpy.mock.calls[0][0] as Request;
    expect(await request.json()).toEqual(body);
  });
});

describe("saving a license a state's staff entered", () => {
  it("sends the license to the state's records", async () => {
    const body = {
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

    expect(await saveLicense("KS", body)).toEqual({ created: true });
    const request = fetchSpy.mock.calls[0][0] as Request;
    expect(await request.json()).toEqual(body);
  });
});

describe("the address of an application's review page", () => {
  it("carries the application's ID as a query parameter", () => {
    expect(caseHref("3d7e2a91")).toBe("/applications/case?id=3d7e2a91");
  });
});
