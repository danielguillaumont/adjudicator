/**
 * Bounded API requests. A timeout means the outcome of a write is UNKNOWN:
 * the server may have committed it before the browser lost the response.
 */
export class RequestTimeoutError extends Error {
  constructor() {
    super("The request timed out. The server may still have saved the change; refresh to check.");
    this.name = "RequestTimeoutError";
  }
}

/** A completed error response from the API, carrying its specific message. */
export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
    this.name = "ApiError";
  }
}

export async function withTimeout<T>(
  operation: (signal: AbortSignal) => Promise<T>,
  timeoutMs = 15_000,
): Promise<T> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new RequestTimeoutError());
    }, timeoutMs);
  });
  try {
    return await Promise.race([operation(controller.signal), deadline]);
  } catch (cause) {
    if (controller.signal.aborted) throw new RequestTimeoutError();
    throw cause;
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

/** Turn an API error body into one specific sentence for the user. */
export function errorMessage(status: number, body: unknown): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: unknown; loc?: unknown };
      const field = Array.isArray(first.loc) ? first.loc.filter((p) => p !== "body").join(".") : "";
      if (typeof first.msg === "string") return field ? `${field}: ${first.msg}` : first.msg;
    }
  }
  if (status === 404) return "Not found. It may have been removed; go back and refresh.";
  if (status >= 500) return "The API failed to handle this request. Check the API logs and try again.";
  return `The API rejected this request (HTTP ${status}).`;
}
