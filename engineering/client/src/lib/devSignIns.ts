import type { SignInEntry } from "src/lib/auth";

/**
 * Returns the email address of every user in the entry's local Cognito pool,
 * sorted, for the sign-in page's development-only list (ADR-0020). The email is
 * read from the user's attributes: in a pool where users sign in by email, as
 * these are, a user's `Username` is an ID, not the email.
 * Cognito in AWS refuses this call without AWS credentials, and a build for a
 * deployed environment does not include this module.
 */
export async function listMockUsers(entry: SignInEntry): Promise<string[]> {
  const response = await fetch(
    `${process.env.NEXT_PUBLIC_COGNITO_ENDPOINT_URL}/`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": "AWSCognitoIdentityProviderService.ListUsers",
      },
      body: JSON.stringify({
        UserPoolId:
          entry === "pa"
            ? process.env.NEXT_PUBLIC_COGNITO_PA_USER_POOL_ID
            : process.env.NEXT_PUBLIC_COGNITO_USER_POOL_ID,
      }),
    },
  );
  if (!response.ok) throw new Error(`${response.status}`);
  const { Users } = (await response.json()) as {
    Users: { Attributes: { Name: string; Value: string }[] }[];
  };
  return Users.flatMap((user) =>
    user.Attributes.filter((attribute) => attribute.Name === "email").map(
      (attribute) => attribute.Value,
    ),
  ).sort();
}
