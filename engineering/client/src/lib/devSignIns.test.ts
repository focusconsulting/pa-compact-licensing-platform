import { describe, expect, it, vi } from "vitest";

import { answerFetch } from "src/tests/fetch";
import { listMockUsers } from "./devSignIns";

/** A user as ListUsers returns it: an ID as its username, and its attributes as name and value pairs. */
function userWithAttributes(attributes: Record<string, string>) {
  return {
    Username: crypto.randomUUID(),
    Attributes: Object.entries(attributes).map(([Name, Value]) => ({
      Name,
      Value,
    })),
  };
}

describe("listMockUsers", () => {
  it("lists the staff pool's emails from the local Cognito in alphabetical order", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_ENDPOINT_URL", "http://cognito.test");
    vi.stubEnv("NEXT_PUBLIC_COGNITO_USER_POOL_ID", "local_licensing");
    const fetchSpy = answerFetch({
      Users: [
        userWithAttributes({ email: "sam.submitted@demo.example" }),
        userWithAttributes({ email: "avery.active@demo.example" }),
      ],
    });

    const emails = await listMockUsers("staff");

    expect(emails).toEqual([
      "avery.active@demo.example",
      "sam.submitted@demo.example",
    ]);
    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://cognito.test/");
    expect(init.headers).toMatchObject({
      "X-Amz-Target": "AWSCognitoIdentityProviderService.ListUsers",
    });
    expect(init.body).toBe('{"UserPoolId":"local_licensing"}');
    vi.unstubAllEnvs();
  });

  it("asks for the PA pool's users for the PA entry", async () => {
    vi.stubEnv("NEXT_PUBLIC_COGNITO_PA_USER_POOL_ID", "local_pa");
    const fetchSpy = answerFetch({ Users: [] });

    await listMockUsers("pa");

    const [, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(init.body).toBe('{"UserPoolId":"local_pa"}');
    vi.unstubAllEnvs();
  });

  it("leaves out a user with no email", async () => {
    answerFetch({
      Users: [
        userWithAttributes({ email: "avery.active@demo.example" }),
        userWithAttributes({ phone_number: "+15555550100" }),
      ],
    });

    expect(await listMockUsers("pa")).toEqual(["avery.active@demo.example"]);
  });

  // Deployed Cognito refuses this unsigned request, so the list is only ever shown locally.
  it("throws when the endpoint answers 400", async () => {
    answerFetch({ __type: "NotAuthorizedException" }, 400);

    await expect(listMockUsers("staff")).rejects.toThrow("400");
  });
});
