import { apiFetch, apiUrl } from '@/shared/api/client'
import { scopedUrl } from '@/lib/workspace-scope'
import type {
  SchemaApplyPolishDecisionsResponse,
  SchemaApplyTargetedRevisionResponse,
  SchemaAutoVerifyChecklistResponse,
  SchemaBuildDocxResponse,
  SchemaCreateFromLibraryPayload,
  SchemaCreateFromLibraryResponse,
  SchemaGateMissingReason,
  SchemaGenerateSectionDraftsResponse,
  SchemaInitWritingProjectPayload,
  SchemaInitWritingProjectResponse,
  SchemaListLibraryProjectsResponse,
  SchemaLockGate1Response,
  SchemaLockGate2Response,
  SchemaLockGate3Response,
  SchemaMeasureLayoutResponse,
  SchemaMeasureWordPdfResponse,
  SchemaPatchWritingProjectConfigResponse,
  SchemaProposeTargetedRevisionResponse,
  SchemaReadWritingProjectResponse,
  SchemaRollbackRevisionResponse,
  SchemaRunVoiceClarityPolishResponse,
  SchemaSaveBrainstormDecisionsResponse,
  SchemaScanDraftStyleResponse,
  SchemaUnlockGate1Response,
  SchemaUnlockGate2Response,
  SchemaUnlockGate3Response,
  SchemaUpdateChecklistItemResponse,
  SchemaUpdateSectionDraftResponse,
  SchemaWritingBrainstormResponse,
  SchemaWritingDigestResponse,
  SchemaWritingProjectResponse,
} from '@/contracts/generated/api'
import type {
  ApplyPolishDecisionsInput,
  ApplyRevisionInput,
  AutoVerifyChecklistInput,
  BuildDocxInput,
  GenerateSectionDraftsInput,
  LockGate1Input,
  LockGate2Input,
  LockGate3Input,
  MeasureLayoutInput,
  PatchWritingProjectConfigInput,
  ProposeRevisionInput,
  RollbackRevisionInput,
  RunVoicePolishInput,
  SaveBrainstormDecisionsInput,
  UnlockGate1Input,
  UnlockGate2Input,
  UnlockGate3Input,
  UpdateChecklistItemInput,
  UpdateSectionDraftInput,
  WritingArtifactKind,
  WritingBrainstormInput,
  WritingDigestInput,
  WritingPresetsResponse,
  WritingSampleUploadInput,
} from './types'

const API_BASE = '/api/writing-workbench'

export interface WritingWorkbenchErrorShape {
  status: number
  reason: string
  message: string
  field?: string
  details?: Record<string, unknown>
  missing_reasons?: readonly SchemaGateMissingReason[]
  confirmation_required?: boolean
  detail?: unknown
}

export class WritingWorkbenchError extends Error {
  readonly status: number
  readonly reason: string
  readonly field?: string
  readonly details?: Record<string, unknown>
  readonly missing_reasons?: readonly SchemaGateMissingReason[]
  readonly confirmation_required?: boolean
  readonly detail?: unknown

  constructor(shape: WritingWorkbenchErrorShape) {
    super(shape.message)
    this.name = 'WritingWorkbenchError'
    Object.setPrototypeOf(this, WritingWorkbenchError.prototype)
    this.status = shape.status
    this.reason = shape.reason
    this.field = shape.field
    this.details = shape.details
    this.missing_reasons = shape.missing_reasons
    this.confirmation_required = shape.confirmation_required
    this.detail = shape.detail
  }
}

function encodePathPart(value: string | number): string {
  return encodeURIComponent(String(value))
}

function projectPath(taskId: string): string {
  return `${API_BASE}/projects/${encodePathPart(taskId)}`
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function detailMessage(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (isRecord(detail) && typeof detail.message === 'string' && detail.message.trim()) {
    return detail.message
  }
  return fallback
}

function writingErrorFromBody(status: number, statusText: string, body: unknown): WritingWorkbenchError {
  const fallback = statusText || `Request failed with status ${status}`
  const detail = isRecord(body) && 'detail' in body ? body.detail : body

  if (Array.isArray(detail)) {
    return new WritingWorkbenchError({
      status,
      reason: status === 422 ? 'validation_error' : `http_${status}`,
      message: fallback,
      details: { validation: detail },
      detail,
    })
  }

  if (!isRecord(detail)) {
    return new WritingWorkbenchError({
      status,
      reason: `http_${status}`,
      message: detailMessage(detail, fallback),
      detail,
    })
  }

  const details = isRecord(detail.details) ? detail.details : undefined
  const missingReasons = Array.isArray(detail.missing_reasons)
    ? (detail.missing_reasons as readonly SchemaGateMissingReason[])
    : undefined

  return new WritingWorkbenchError({
    status,
    reason:
      (typeof detail.reason === 'string' && detail.reason) ||
      (typeof detail.code === 'string' && detail.code) ||
      `http_${status}`,
    message: detailMessage(detail, fallback),
    field: typeof detail.field === 'string' ? detail.field : undefined,
    details,
    missing_reasons: missingReasons,
    confirmation_required:
      typeof detail.confirmation_required === 'boolean' ? detail.confirmation_required : undefined,
    detail,
  })
}

function networkFailure(error: unknown): WritingWorkbenchError {
  const aborted = error instanceof Error && error.name === 'AbortError'
  const message = aborted
    ? 'Request was cancelled'
    : error instanceof Error && error.message
      ? error.message
      : 'Unable to reach the server'
  return new WritingWorkbenchError({
    status: 0,
    reason: aborted ? 'request_aborted' : 'network_error',
    message,
  })
}

async function responseBody(response: Response): Promise<unknown> {
  let text: string
  try {
    text = await response.text()
  } catch (error) {
    throw new WritingWorkbenchError({
      status: response.status,
      reason: 'response_body_error',
      message: error instanceof Error && error.message ? error.message : 'The response body could not be read',
    })
  }
  if (!text.trim()) return undefined
  try {
    return JSON.parse(text) as unknown
  } catch {
    return text
  }
}

async function writingFetch(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await apiFetch(apiUrl(path), init)
  } catch (error) {
    if (error instanceof WritingWorkbenchError) throw error
    throw networkFailure(error)
  }
}

async function writingJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await writingFetch(path, init)
  const body = await responseBody(response)
  if (!response.ok) throw writingErrorFromBody(response.status, response.statusText, body)
  if (!isRecord(body)) {
    throw new WritingWorkbenchError({
      status: response.status,
      reason: 'invalid_response',
      message: 'The server returned an invalid JSON response',
      detail: body,
    })
  }
  return body as T
}

function jsonInit(method: string, payload: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }
}

function withoutClientIdentity(input: object): Record<string, unknown> {
  const payload = { ...(input as Record<string, unknown>) }
  delete payload.workspace_id
  delete payload.task_id
  return payload
}

function mutationPayload(input: object, expectedUpdatedAt: string): Record<string, unknown> {
  return {
    ...withoutClientIdentity(input),
    expected_updated_at: expectedUpdatedAt,
  }
}

async function postJson<T>(path: string, payload: unknown): Promise<T> {
  return writingJson<T>(path, jsonInit('POST', payload))
}

async function putJson<T>(path: string, payload: unknown): Promise<T> {
  return writingJson<T>(path, jsonInit('PUT', payload))
}

export function listWritingPresets(): Promise<WritingPresetsResponse> {
  return writingJson<WritingPresetsResponse>(`${API_BASE}/presets`)
}

export function createWritingProjectFromLibrary(
  input: SchemaCreateFromLibraryPayload,
): Promise<SchemaCreateFromLibraryResponse> {
  return postJson<SchemaCreateFromLibraryResponse>(
    `${API_BASE}/projects/from-library`,
    withoutClientIdentity(input),
  )
}

export function readWritingProject(taskId: string): Promise<SchemaReadWritingProjectResponse> {
  return writingJson<SchemaReadWritingProjectResponse>(projectPath(taskId))
}

export function initWritingProject(
  taskId: string,
  input: SchemaInitWritingProjectPayload,
): Promise<SchemaInitWritingProjectResponse> {
  return postJson<SchemaInitWritingProjectResponse>(
    `${projectPath(taskId)}/init`,
    withoutClientIdentity(input),
  )
}

export function patchWritingProjectConfig(
  taskId: string,
  input: PatchWritingProjectConfigInput,
  expectedUpdatedAt: string,
): Promise<SchemaPatchWritingProjectConfigResponse> {
  return writingJson<SchemaPatchWritingProjectConfigResponse>(
    `${projectPath(taskId)}/config`,
    jsonInit('PATCH', mutationPayload(input, expectedUpdatedAt)),
  )
}

export function uploadWritingSample(
  taskId: string,
  input: WritingSampleUploadInput,
  expectedUpdatedAt: string,
): Promise<SchemaWritingProjectResponse> {
  const form = new FormData()
  form.append('classification', input.classification)
  form.append('expected_updated_at', expectedUpdatedAt)
  form.append('file', input.file)
  return writingJson<SchemaWritingProjectResponse>(`${projectPath(taskId)}/samples`, {
    method: 'POST',
    body: form,
  })
}

export function deleteWritingSample(
  taskId: string,
  sampleId: string,
  expectedUpdatedAt: string,
): Promise<SchemaWritingProjectResponse> {
  const query = encodeURIComponent(expectedUpdatedAt)
  return writingJson<SchemaWritingProjectResponse>(
    `${projectPath(taskId)}/samples/${encodePathPart(sampleId)}?expected_updated_at=${query}`,
    { method: 'DELETE' },
  )
}

export function runWritingDigest(
  taskId: string,
  input: WritingDigestInput,
  expectedUpdatedAt: string,
): Promise<SchemaWritingDigestResponse> {
  return postJson<SchemaWritingDigestResponse>(
    `${projectPath(taskId)}/phase01/digest`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function runWritingBrainstorm(
  taskId: string,
  input: WritingBrainstormInput,
  expectedUpdatedAt: string,
): Promise<SchemaWritingBrainstormResponse> {
  return postJson<SchemaWritingBrainstormResponse>(
    `${projectPath(taskId)}/phase2/brainstorm`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function saveWritingBrainstormDecisions(
  taskId: string,
  input: SaveBrainstormDecisionsInput,
  expectedUpdatedAt: string,
): Promise<SchemaSaveBrainstormDecisionsResponse> {
  return putJson<SchemaSaveBrainstormDecisionsResponse>(
    `${projectPath(taskId)}/phase2/decisions`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function lockWritingGate1(
  taskId: string,
  input: LockGate1Input,
  expectedUpdatedAt: string,
): Promise<SchemaLockGate1Response> {
  return postJson<SchemaLockGate1Response>(
    `${projectPath(taskId)}/gates/gate1/lock`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function unlockWritingGate1(
  taskId: string,
  input: UnlockGate1Input,
  expectedUpdatedAt: string,
): Promise<SchemaUnlockGate1Response> {
  return postJson<SchemaUnlockGate1Response>(
    `${projectPath(taskId)}/gates/gate1/unlock`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function autoVerifyWritingChecklist(
  taskId: string,
  input: AutoVerifyChecklistInput,
  expectedUpdatedAt: string,
): Promise<SchemaAutoVerifyChecklistResponse> {
  return postJson<SchemaAutoVerifyChecklistResponse>(
    `${projectPath(taskId)}/phase34/verify/auto`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function updateWritingChecklistItem(
  taskId: string,
  itemId: string,
  input: UpdateChecklistItemInput,
  expectedUpdatedAt: string,
): Promise<SchemaUpdateChecklistItemResponse> {
  return putJson<SchemaUpdateChecklistItemResponse>(
    `${projectPath(taskId)}/phase34/checklist/${encodePathPart(itemId)}`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function generateWritingSectionDrafts(
  taskId: string,
  input: GenerateSectionDraftsInput,
  expectedUpdatedAt: string,
): Promise<SchemaGenerateSectionDraftsResponse> {
  return postJson<SchemaGenerateSectionDraftsResponse>(
    `${projectPath(taskId)}/phase34/draft`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function updateWritingSectionDraft(
  taskId: string,
  sectionId: string,
  input: UpdateSectionDraftInput,
  expectedUpdatedAt: string,
): Promise<SchemaUpdateSectionDraftResponse> {
  return putJson<SchemaUpdateSectionDraftResponse>(
    `${projectPath(taskId)}/phase34/sections/${encodePathPart(sectionId)}`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function lockWritingGate2(
  taskId: string,
  input: LockGate2Input,
  expectedUpdatedAt: string,
): Promise<SchemaLockGate2Response> {
  return postJson<SchemaLockGate2Response>(
    `${projectPath(taskId)}/gates/gate2/lock`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function unlockWritingGate2(
  taskId: string,
  input: UnlockGate2Input,
  expectedUpdatedAt: string,
): Promise<SchemaUnlockGate2Response> {
  return postJson<SchemaUnlockGate2Response>(
    `${projectPath(taskId)}/gates/gate2/unlock`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function scanWritingDraftStyle(taskId: string): Promise<SchemaScanDraftStyleResponse> {
  return writingJson<SchemaScanDraftStyleResponse>(`${projectPath(taskId)}/phase5/scan`, {
    method: 'POST',
  })
}

export function runWritingVoicePolish(
  taskId: string,
  input: RunVoicePolishInput,
  expectedUpdatedAt: string,
): Promise<SchemaRunVoiceClarityPolishResponse> {
  return postJson<SchemaRunVoiceClarityPolishResponse>(
    `${projectPath(taskId)}/phase5/polish`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function applyWritingPolishDecisions(
  taskId: string,
  input: ApplyPolishDecisionsInput,
  expectedUpdatedAt: string,
): Promise<SchemaApplyPolishDecisionsResponse> {
  return putJson<SchemaApplyPolishDecisionsResponse>(
    `${projectPath(taskId)}/phase5/apply`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function buildWritingDocx(
  taskId: string,
  input: BuildDocxInput,
  expectedUpdatedAt: string,
): Promise<SchemaBuildDocxResponse> {
  return postJson<SchemaBuildDocxResponse>(
    `${projectPath(taskId)}/phase6/build-docx`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function measureWritingLayout(
  taskId: string,
  input: MeasureLayoutInput,
  expectedUpdatedAt: string,
): Promise<SchemaMeasureLayoutResponse> {
  return postJson<SchemaMeasureLayoutResponse>(
    `${projectPath(taskId)}/phase6/measure`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function measureWritingWordPdf(
  taskId: string,
  file: File,
  expectedUpdatedAt: string,
): Promise<SchemaMeasureWordPdfResponse> {
  const form = new FormData()
  form.append('expected_updated_at', expectedUpdatedAt)
  form.append('file', file)
  return writingJson<SchemaMeasureWordPdfResponse>(`${projectPath(taskId)}/phase6/measure-word-pdf`, {
    method: 'POST',
    body: form,
  })
}

export function proposeWritingRevision(
  taskId: string,
  input: ProposeRevisionInput,
  expectedUpdatedAt: string,
): Promise<SchemaProposeTargetedRevisionResponse> {
  return postJson<SchemaProposeTargetedRevisionResponse>(
    `${projectPath(taskId)}/phase65/revisions/propose`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function applyWritingRevision(
  taskId: string,
  input: ApplyRevisionInput,
  expectedUpdatedAt: string,
): Promise<SchemaApplyTargetedRevisionResponse> {
  return postJson<SchemaApplyTargetedRevisionResponse>(
    `${projectPath(taskId)}/phase65/revisions/apply`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function rollbackWritingRevision(
  taskId: string,
  snapshotId: string,
  input: RollbackRevisionInput,
  expectedUpdatedAt: string,
): Promise<SchemaRollbackRevisionResponse> {
  return postJson<SchemaRollbackRevisionResponse>(
    `${projectPath(taskId)}/phase65/revisions/${encodePathPart(snapshotId)}/rollback`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function lockWritingGate3(
  taskId: string,
  input: LockGate3Input,
  expectedUpdatedAt: string,
): Promise<SchemaLockGate3Response> {
  return postJson<SchemaLockGate3Response>(
    `${projectPath(taskId)}/gates/gate3/lock`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function unlockWritingGate3(
  taskId: string,
  input: UnlockGate3Input,
  expectedUpdatedAt: string,
): Promise<SchemaUnlockGate3Response> {
  return postJson<SchemaUnlockGate3Response>(
    `${projectPath(taskId)}/gates/gate3/unlock`,
    mutationPayload(input, expectedUpdatedAt),
  )
}

export function listLibraryWritingProjects(libraryId: string): Promise<SchemaListLibraryProjectsResponse> {
  return writingJson<SchemaListLibraryProjectsResponse>(
    `${API_BASE}/libraries/${encodePathPart(libraryId)}/projects`,
  )
}

export function writingArtifactUrl(taskId: string, kind: WritingArtifactKind): string {
  return scopedUrl(`${projectPath(taskId)}/phase6/export/${kind}`)
}

export function writingPreviewUrl(taskId: string, page: number): string {
  return scopedUrl(`${projectPath(taskId)}/phase6/preview/${encodePathPart(page)}`)
}

export interface WritingArtifactDownload {
  kind: WritingArtifactKind
  blob: Blob
  filename: string
}

function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)
  if (encoded?.[1]) {
    let decoded: string | undefined
    try {
      decoded = decodeURIComponent(encoded[1].trim())
    } catch {
      decoded = undefined
    }
    if (decoded) return decoded
  }
  const plain = /filename="?([^";]+)"?/i.exec(header)
  return plain?.[1]?.trim() || fallback
}

async function blobOrWritingError(response: Response): Promise<Blob> {
  if (!response.ok) {
    const body = await responseBody(response)
    throw writingErrorFromBody(response.status, response.statusText, body)
  }
  try {
    return await response.blob()
  } catch (error) {
    throw new WritingWorkbenchError({
      status: response.status,
      reason: 'response_body_error',
      message: error instanceof Error && error.message ? error.message : 'The response body could not be read',
    })
  }
}

export async function fetchWritingArtifact(
  taskId: string,
  kind: WritingArtifactKind,
  options: { signal?: AbortSignal } = {},
): Promise<WritingArtifactDownload> {
  const response = await writingFetch(writingArtifactUrl(taskId, kind), {
    cache: 'no-store',
    signal: options.signal,
  })
  const blob = await blobOrWritingError(response)
  return {
    kind,
    blob,
    filename: filenameFromDisposition(
      response.headers.get('content-disposition'),
      `writing-${taskId}.${kind}`,
    ),
  }
}

export async function downloadWritingArtifact(
  taskId: string,
  kind: WritingArtifactKind,
  options: { signal?: AbortSignal } = {},
): Promise<WritingArtifactDownload> {
  const artifact = await fetchWritingArtifact(taskId, kind, options)
  if (
    typeof document !== 'undefined' &&
    typeof URL !== 'undefined' &&
    typeof URL.createObjectURL === 'function'
  ) {
    const objectUrl = URL.createObjectURL(artifact.blob)
    const anchor = document.createElement('a')
    anchor.href = objectUrl
    anchor.download = artifact.filename
    anchor.style.display = 'none'
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    globalThis.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
  }
  return artifact
}
