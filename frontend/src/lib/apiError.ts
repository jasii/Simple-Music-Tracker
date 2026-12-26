/** A request the server refused, or one that never reached it (status 0). */
export class ApiError extends Error {
  status: number;
  /** The parsed JSON answer; undefined when there was none. */
  body: any;
  constructor(message: string, status: number, body?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}
