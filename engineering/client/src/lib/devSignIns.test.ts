import { afterEach, describe, expect, it, vi } from "vitest";

import { answerFetch } from "src/tests/fetch";
import { listMockUsers } from "./devSignIns";

/** Makes a user as Cognito's ListUsers call returns it: an ID as its username, and `attributes` as name and value pairs. */
function makeCognitoUserWithAttributes(attributes: Record<string, string>) {
  return {
    Username: crypto.randomUUID(),
    Attributes: Object.entries(attributes).map(([Name, Value]) => ({
      Name,
      Value,
    })),
  };
}

afterEach(() => {
  vi.unstubAllEnvs();
});

/** The request that asks the Cognito mock at http://cognito.test to list the users of `userPoolId`. */
function makeListUsersRequest(userPoolId: string) {
  return [
    "http://cognito.test/",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": "AWSCognitoIdentityProviderService.ListUsers",
      },
      body: JSON.stringify({ UserPoolId: userPoolId }),
    },
  ];
}

// The Cognito mock is the local service that stands in for Cognito. A user pool is a list of
// accounts: PAs are kept in one and staff in another.
describe("listing the users of the Cognito mock", () => {
  it("returns the emails of the users the Cognito mock lists, in alphabetical order", async () => {
    answerFetch({
      Users: [
        makeCognitoUserWithAttributes({ email: "sam.submitted@demo.example" }),
        makeCognitoUserWithAttributes({ email: "avery.active@demo.example" }),
      ],
    });

    const emails = await listMockUsers("staff");

    expect(emails).toEqual([
      "avery.active@demo.example",
      "sam.submitted@demo.example",
    ]);
  });

  it("asks the Cognito mock for the users of the staff user pool for the staff sign-in page", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "http://cognito.test");
    vi.stubEnv("NEXT_PUBLIC_COGNITO_USER_POOL_ID", "local_licensing");
    const fetchSpy = answerFetch({ Users: [] });

    await listMockUsers("staff");

    expect(fetchSpy.mock.calls).toEqual([
      makeListUsersRequest("local_licensing"),
    ]);
  });

  it("asks the Cognito mock for the users of the PA user pool for the PA sign-in page", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "http://cognito.test");
    vi.stubEnv("NEXT_PUBLIC_COGNITO_PA_USER_POOL_ID", "local_pa");
    const fetchSpy = answerFetch({ Users: [] });

    await listMockUsers("pa");

    expect(fetchSpy.mock.calls).toEqual([makeListUsersRequest("local_pa")]);
  });

  it("leaves out a user with no email", async () => {
    answerFetch({
      Users: [
        makeCognitoUserWithAttributes({ email: "avery.active@demo.example" }),
        makeCognitoUserWithAttributes({ phone_number: "+15555550100" }),
      ],
    });

    expect(await listMockUsers("pa")).toEqual(["avery.active@demo.example"]);
  });

  // Cognito in AWS refuses this request, which carries no AWS credentials, so the list is only
  // ever shown locally.
  it("rejects with the status code when the request is answered 400", async () => {
    answerFetch({ __type: "NotAuthorizedException" }, 400);

    await expect(listMockUsers("staff")).rejects.toThrow("400");
  });
});
