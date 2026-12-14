/** A failed API call. `code` is the API's error code, or the HTTP status when the response body has none. */
export class ApiError extends Error {
  constructor(
    readonly code: string,
    readonly details: string[] = [],
  ) {
    super(code);
  }
}
