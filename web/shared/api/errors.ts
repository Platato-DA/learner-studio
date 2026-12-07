// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
export type AppErrorScope =
  | "turn"
  | "session"
  | "runtime"
  | "settings"
  | "network";

/** A JSON-shaped machine parameter carried by an error response. */
export type AppErrorDetailValue =
  | string
  | number
  | boolean
  | null
  | AppErrorDetailValue[]
  | { [key: string]: AppErrorDetailValue };

export interface AppError {
  code: string;
  message: string;
  retryable: boolean;
  scope: AppErrorScope;
  correlationId?: string;
  status?: number;
  /**
   * Machine-readable parameters a localized UI can interpolate or inspect.
   * Most are scalars (e.g. a file suffix); structured conflicts may also carry
   * a nested object, so the boundary must not silently drop it.
   */
  details?: Record<string, AppErrorDetailValue>;
}

export class ApiError extends Error {
  readonly appError: AppError;

  constructor(appError: AppError, options?: ErrorOptions) {
    super(appError.message, options);
    this.name = "ApiError";
    this.appError = appError;
  }

  get code(): string {
    return this.appError.code;
  }

  get retryable(): boolean {
    return this.appError.retryable;
  }

  get correlationId(): string | undefined {
    return this.appError.correlationId;
  }

  get status(): number | undefined {
    return this.appError.status;
  }

  get details(): Record<string, AppErrorDetailValue> | undefined {
    return this.appError.details;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}
