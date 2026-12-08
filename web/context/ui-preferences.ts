// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import {
  writeStoredCodeBlockShowLineNumbers,
  writeStoredCodeBlockTheme,
  writeStoredCodeBlockWrapLongLines,
  writeStoredLanguage,
  writeStoredResponseLanguage,
  type ResponseLanguage,
} from "@/context/app-shell-storage";
import type { AppLanguage } from "@/i18n/init";
import { apiFetch, apiUrl } from "@/lib/api";
import { setTheme as applyThemePreference, type Theme } from "@/lib/theme";

export type UiPreferenceValues = {
  theme: Theme;
  language: AppLanguage;
  response_language: ResponseLanguage;
  code_block_theme: string;
  code_block_show_line_numbers: boolean;
  code_block_wrap_long_lines: boolean;
};

export type UiPreferencePatch = Partial<UiPreferenceValues>;
type UiPreferenceField = keyof UiPreferenceValues;

type FieldState = {
  sequence: number;
  tail: Promise<void>;
  rollbackBase: unknown;
};

const fieldStates = new Map<UiPreferenceField, FieldState>();

export function applyUiPreferenceLocally(patch: UiPreferencePatch): void {
  if (patch.theme !== undefined) applyThemePreference(patch.theme);
  if (patch.language !== undefined) writeStoredLanguage(patch.language);
  if (patch.response_language !== undefined)
    writeStoredResponseLanguage(patch.response_language);
  if (patch.code_block_theme !== undefined)
    writeStoredCodeBlockTheme(patch.code_block_theme);
  if (patch.code_block_show_line_numbers !== undefined)
    writeStoredCodeBlockShowLineNumbers(patch.code_block_show_line_numbers);
  if (patch.code_block_wrap_long_lines !== undefined)
    writeStoredCodeBlockWrapLongLines(patch.code_block_wrap_long_lines);
}

async function errorDetail(response: Response): Promise<string> {
  try {
    const body = await response.json() as { detail?: unknown; message?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) return body.detail;
    if (typeof body.message === "string" && body.message.trim()) return body.message;
  } catch {}
  return `HTTP ${response.status}`;
}

/** A rejected settings write that carries the backend's HTTP status. */
export class UiPreferenceWriteError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "UiPreferenceWriteError";
    this.status = status;
  }
}

export async function putUiPreferencePatch(
  patch: UiPreferencePatch,
  fetcher: typeof apiFetch = apiFetch,
): Promise<void> {
  const response = await fetcher(apiUrl("/api/settings/ui"), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
    skipAuthRedirect: true,
  });
  if (!response.ok) {
    throw new UiPreferenceWriteError(await errorDetail(response), response.status);
  }
}

export async function updateUiPreference<Field extends UiPreferenceField>(
  field: Field,
  value: UiPreferenceValues[Field],
  previous: UiPreferenceValues[Field],
  options: {
    onLocal?: (patch: UiPreferencePatch) => void;
    fetcher?: typeof apiFetch;
    keepLocalOnUnauthorized?: boolean;
  } = {},
): Promise<void> {
  const fetcher = options.fetcher ?? apiFetch;
  let state = fieldStates.get(field);
  if (!state) {
    state = { sequence: 0, tail: Promise.resolve(), rollbackBase: previous };
    fieldStates.set(field, state);
  }
  state.sequence += 1;
  const sequence = state.sequence;
  const nextPatch = { [field]: value } as UiPreferencePatch;
  applyUiPreferenceLocally(nextPatch);
  options.onLocal?.(nextPatch);

  const run = state.tail.catch(() => undefined).then(async () => {
    await putUiPreferencePatch({ [field]: value } as UiPreferencePatch, fetcher);
  });
  state.tail = run;

  try {
    await run;
    state.rollbackBase = value;
  } catch (error) {
    if (
      options.keepLocalOnUnauthorized === true &&
      error instanceof UiPreferenceWriteError &&
      error.status === 401
    ) {
      state.rollbackBase = value;
      return;
    }
    if (state.sequence === sequence) {
      const rollbackPatch = {
        [field]: state.rollbackBase ?? previous,
      } as UiPreferencePatch;
      applyUiPreferenceLocally(rollbackPatch);
      options.onLocal?.(rollbackPatch);
    }
    throw error;
  } finally {
    if (state.tail === run && state.sequence === sequence) {
      fieldStates.delete(field);
    }
  }
}
