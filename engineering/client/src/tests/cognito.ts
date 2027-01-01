/** Makes an error as Cognito rejects a request with: an `Error` that carries Cognito's `code`. */
export function makeCognitoError(code: string): Error {
  return Object.assign(new Error(code), { code });
}
