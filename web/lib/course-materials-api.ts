import { extractBase64FromDataUrl, readFileAsDataUrl } from "@/lib/file-attachments";
import { apiFetch, apiUrl } from "@/lib/api";
import type { StudyCourse } from "@/lib/courses-api";
import { randomUuid } from "@/lib/random-uuid";
import type { CoursePageAttachment } from "@/lib/workspace-drafts";
import { scopedUrl } from "@/lib/workspace-scope";
import { ApiError, type AppErrorDetailValue } from "@/shared/api/errors";

/**
 * Courseware, as the reader on the server saw it.
 *
 * Nothing here is a summary of a summary: a knowledge point carries the page it
 * came from and the exact characters it cites, so a student can open the
 * original and check the claim instead of trusting the card.
 */

export type PageStatus = "available" | "partial" | "unavailable";
export type MaterialStatus =
  | "queued"
  | "parsing"
  | "ready"
  | "partial"
  | "failed"
  | "awaiting_vision"
  | "interrupted";
export type PointStatus = "candidate" | "confirmed" | "stale";
export type AlignmentStatus = "unmatched" | "candidate" | "confirmed";

/** What one numbered unit of the original is: a page, a slide, or a block of paragraphs. */
export type PageKind = 'page' | 'slide' | 'block';

export interface CourseMaterialPage {
  visual_text?: string;
  visual_read?: boolean;
  number: number;
  status: PageStatus;
  /** Machine reason, e.g. `sparse_text` or `image_only`. */
  reason: string;
  characters: number;
  ocr: boolean;
  images: number;
  text: string;
}

export interface MaterialEvidence {
  page: number;
  /** Character offsets into the stored page text. */
  start: number;
  end: number;
  quote: string;
  quote_hash: string;
  ocr: boolean;
}

export interface SyllabusMatch {
  unit_id: string;
  score: number;
  basis: string;
}

export interface KnowledgePoint {
  id: string;
  chapter_id: string;
  title: string;
  summary: string;
  page: number;
  evidence: MaterialEvidence[];
  syllabus_matches: SyllabusMatch[];
  status: PointStatus;
  confirmed_at: number;
  terms: string[];
}

export interface MaterialChapter {
  id: string;
  title: string;
  start_page: number;
  end_page: number;
  pages: number[];
  /** `toc`, `heading` or `pages` — how the chapter was decided. */
  source: string;
}

export interface MaterialUnitView {
  unit_id: string;
  title: string;
  /** `null` means the student has not said — which is not the same as equal. */
  weight: number | null;
  exam_date: string;
  status: AlignmentStatus;
  candidates: { point_id: string; title: string; score: number }[];
}

export interface PageCounts {
  available: number;
  partial: number;
  unavailable: number;
  ocr: number;
}

export interface CourseMaterial {
  id: string;
  course_id: string;
  filename: string;
  /** sha256 of the stored original. Evidence is only valid for this version. */
  version: string;
  size_bytes: number;
  page_count: number;
  page_kind: PageKind;
  parser: string;
  parser_signature: string;
  status: MaterialStatus;
  reason: string;
  created_at: number;
  updated_at: number;
  task_id: string;
  counts: PageCounts;
  chapters: MaterialChapter[];
  knowledge_points: KnowledgePoint[];
  units: MaterialUnitView[];
  alignment_version: string;
  alignment_source: string;
  alignment_updated_at: number;
  resource_id: string;
}

export interface MaterialJob {
  task_id: string;
  state: string;
  course_id: string;
  material_id: string;
  attempt: number;
  pages_done: number;
  pages_total: number;
  message: string;
  started_at: number;
  updated_at: number;
}

export interface MaterialCapability {
  formats: string[];
  max_pages: number;
  max_bytes?: number;
  ocr: boolean;
}

export interface EvidenceReading {
  point_id: string;
  title: string;
  material_id: string;
  filename: string;
  version: string;
  status: PointStatus;
  page: number;
  quote: string;
  evidence: MaterialEvidence[];
  /** `ok` when the quote still matches the stored original. */
  reason: "ok" | "stale_evidence";
  stale: boolean;
}

async function expectJson<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const raw = payload && typeof payload === "object"
      ? (payload as { detail?: unknown }).detail
      : undefined;
    // Rejections arrive structured ({code, message, …params}) so the UI can
    // localize from the machine code; anything else stays a plain string.
    const structured =
      raw && typeof raw === "object" && typeof (raw as { code?: unknown }).code === "string"
        ? (raw as { code: string; message?: unknown } & Record<string, unknown>)
        : null;
    const detail = structured
      ? String(structured.message ?? "").trim()
      : typeof raw === "string"
        ? raw.trim()
        : "";
    const details: Record<string, AppErrorDetailValue> = {};
    if (structured) {
      for (const [key, value] of Object.entries(structured)) {
        if (key === "code" || key === "message") continue;
        // `Response.json()` has already constrained this to JSON values. Keep
        // nested conflict metadata intact instead of silently reducing every
        // machine detail to the scalar subset used for interpolation.
        details[key] = value as AppErrorDetailValue;
      }
    }
    throw new ApiError({
      code: structured ? structured.code : `http_${response.status}`,
      message: detail || `Request failed (${response.status})`,
      retryable:
        !structured &&
        (response.status === 408 ||
          response.status === 429 ||
          response.status >= 500),
      scope: "network",
      status: response.status,
      details: Object.keys(details).length ? details : undefined,
    });
  }
  return payload as T;
}

const base = (courseId: string) =>
  `/api/courses/${encodeURIComponent(courseId)}/materials`;

// Include legacy Office files so they can receive the server's conversion hint.
export const courseMaterialFileAccept = ".pdf,.docx,.pptx,.md,.markdown,.txt,.jpg,.jpeg,.png,.webp,.doc,.ppt";

/**
 * Byte ceiling for one courseware original, identical to the server's
 * `MAX_MATERIAL_BYTES` in `deeptutor/services/course_materials/service.py`.
 * Both sides pin 25 MiB (26,214,400 bytes) with their own boundary tests: the
 * client prechecks so an oversized file is never transmitted, and the server
 * stays the enforcing boundary.
 */
export const COURSE_MATERIAL_MAX_BYTES = 25 * 1024 * 1024;

/** Formats the server can read. Legacy Office is refused with a conversion hint. */
export const COURSE_MATERIAL_SUPPORTED_EXTENSIONS: readonly string[] = [
  ".pdf",
  ".docx",
  ".pptx",
  ".md",
  ".markdown",
  ".txt",
  ".jpg",
  ".jpeg",
  ".png",
  ".webp",
];

const LEGACY_TARGET: Record<string, string> = { ".doc": ".docx", ".ppt": ".pptx" };

// Python's str.isprintable() excludes the Unicode Other and Separator
// categories, with ASCII space as the one printable separator. Keep the same
// rule here: the server sanitizes the multipart filename before checking its
// suffix, so looking at the browser's raw name can disagree with the boundary.
const PYTHON_NON_PRINTABLE = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}\p{Zl}\p{Zp}\p{Zs}]/u;

const FILENAME_EXTENSION = /(\.[A-Za-z0-9]{1,32})$/;
export const COURSE_MATERIAL_FILENAME_MAX_CHARS = 180;

/**
 * Mirror `_safe_filename` in deeptutor/services/course_materials/service.py.
 * Long names keep their complete extension and truncate only the stem.
 */
export function safeFilename(name: string): string {
  const raw = String(name || "").replace(/\\/g, "/");
  const base = raw.slice(raw.lastIndexOf("/") + 1);
  let printable = "";
  for (const char of base) {
    if (char === " " || !PYTHON_NON_PRINTABLE.test(char)) printable += char;
  }
  // Python order matters here: whitespace is stripped first, then leading and
  // trailing ASCII dots. Whitespace exposed by the dot strip intentionally
  // remains, because `_safe_filename(...).strip().strip('.')` does not trim
  // a second time.
  const cleaned = printable.trim().replace(/^\.+|\.+$/g, "");
  const characters = Array.from(cleaned);
  if (characters.length <= COURSE_MATERIAL_FILENAME_MAX_CHARS) return cleaned;
  const extension = cleaned.match(FILENAME_EXTENSION)?.[1] ?? "";
  if (extension) {
    const stem = cleaned.slice(0, cleaned.length - extension.length);
    const stemLength = COURSE_MATERIAL_FILENAME_MAX_CHARS - extension.length;
    if (stem && stemLength > 0) {
      return Array.from(stem).slice(0, stemLength).join("") + extension;
    }
  }
  return characters.slice(0, COURSE_MATERIAL_FILENAME_MAX_CHARS).join("");
}

/** Mirror pathlib.Path(clean_name).suffix.lower() for an already-sanitized basename. */
function suffixOf(cleanName: string): string {
  const index = cleanName.lastIndexOf(".");
  return index > 0 && index < cleanName.length - 1
    ? cleanName.slice(index).toLowerCase()
    : "";
}

/** Stable machine codes shared with the server's structured rejection detail. */
export type CourseFileRejectionCode =
  | "file_too_large"
  | "empty_file"
  | "unsupported_file_type"
  | "legacy_file_type"
  | "missing_filename";

export interface CourseFileRejection {
  code: CourseFileRejectionCode;
  suffix: string;
  maxBytes?: number;
  /** For `legacy_file_type`: the format the student can convert to. */
  target?: string;
}

export interface CourseMaterialPrecheckOptions {
  /**
   * Uploads require a usable filename; replacements use the server's
   * replacement rule, which reaches the suffix rejection instead. Both paths
   * refuse the file either way — this only keeps the machine code identical.
   */
  requireFilename?: boolean;
}

/**
 * Decide locally whether the server would accept this file — before a single
 * byte is transmitted. Returns `null` when the file may be sent.
 *
 * The filename rules mirror `_validated_upload` on the server exactly:
 * sanitize the basename first, then derive `Path(clean_name).suffix`, then
 * apply type, empty-file and size checks in that order. In particular `.pdf`
 * is not a PDF filename at the boundary: sanitizing strips the leading dot,
 * leaving `pdf` with no suffix.
 */
export function precheckCourseMaterialFile(
  file: Pick<File, "name" | "size">,
  maxBytes = COURSE_MATERIAL_MAX_BYTES,
  options: CourseMaterialPrecheckOptions = {},
): CourseFileRejection | null {
  const cleanName = safeFilename(file.name || "");
  if ((options.requireFilename ?? true) && !cleanName) {
    return { code: "missing_filename", suffix: "" };
  }
  const suffix = suffixOf(cleanName);
  if (!suffix || !COURSE_MATERIAL_SUPPORTED_EXTENSIONS.includes(suffix)) {
    const target = LEGACY_TARGET[suffix];
    return target
      ? { code: "legacy_file_type", suffix, target }
      : { code: "unsupported_file_type", suffix };
  }
  if (file.size <= 0) return { code: "empty_file", suffix };
  if (file.size > maxBytes) return { code: "file_too_large", suffix, maxBytes };
  return null;
}

function rejectionError(rejection: CourseFileRejection): ApiError {
  const details: Record<string, string | number> = { suffix: rejection.suffix };
  if (rejection.target) details.target = rejection.target;
  if (rejection.maxBytes !== undefined) details.max_bytes = rejection.maxBytes;
  return new ApiError({
    code: rejection.code,
    // English debug fallback; the UI always renders localized copy from `code`.
    message:
      rejection.code === "file_too_large"
        ? `File is larger than ${(rejection.maxBytes ?? COURSE_MATERIAL_MAX_BYTES) / (1024 * 1024)} MiB.`
        : rejection.code === "empty_file"
          ? "The file is empty."
          : rejection.code === "missing_filename"
            ? "A file name is required."
            : rejection.code === "legacy_file_type"
              ? `${rejection.suffix} files cannot be read directly. Save it as ${rejection.target} and add that file instead.`
              : `Unsupported file type: ${rejection.suffix || "none"}`,
    retryable: false,
    scope: "network",
    details,
  });
}

/** The coded rejection an upload error carries, or `null` for other failures. */
export function courseFileRejectionFromError(error: unknown): CourseFileRejection | null {
  if (error instanceof ApiError) {
    const code = error.code;
    if (
      code === "file_too_large" ||
      code === "empty_file" ||
      code === "unsupported_file_type" ||
      code === "legacy_file_type" ||
      code === "missing_filename"
    ) {
      return {
        code,
        suffix: String(error.details?.suffix ?? ""),
        target: error.details?.target ? String(error.details.target) : undefined,
        maxBytes: typeof error.details?.max_bytes === "number" ? error.details.max_bytes : undefined,
      };
    }
  }
  return null;
}

export function courseMaterialOriginalUrl(
  courseId: string,
  materialId: string,
  version: string,
  workspaceId?: string,
  page?: number | null,
) {
  const path = `${base(courseId)}/${encodeURIComponent(materialId)}/original?version=${encodeURIComponent(version)}`;
  // The endpoint intentionally stays an attachment for every file type. The
  // fragment is a consistent local viewer hint and is never sent to the server;
  // it must not become a reason to weaken that download-only boundary.
  const anchor = page && Number.isSafeInteger(page) && page > 0 ? `#page=${page}` : "";
  return scopedUrl(`${path}${anchor}`, workspaceId);
}

export async function listCourseMaterials(
  courseId: string,
): Promise<{ materials: CourseMaterial[]; capability: MaterialCapability }> {
  const response = await apiFetch(apiUrl(base(courseId)), {
    cache: "no-store",
  });
  const payload = await expectJson<{
    materials: CourseMaterial[];
    capability: MaterialCapability;
  }>(response);
  if (!Array.isArray(payload.materials)) throw new Error("Invalid material list");
  return {
    materials: payload.materials,
    capability: payload.capability,
  };
}

export interface CourseMaterialUploadOptions {
  /** Set only after the student explicitly accepts the same-bytes warning. */
  confirmReplace?: boolean;
}

export async function uploadCourseMaterial(
  courseId: string,
  file: File,
  maxBytes?: number,
  options: boolean | CourseMaterialUploadOptions = {},
): Promise<{ material: CourseMaterial; job: MaterialJob }> {
  return sendCourseMaterial(base(courseId), "POST", file, maxBytes, {
    confirmReplace: typeof options === "boolean" ? options : options.confirmReplace === true,
  });
}

export async function importCourseWithMaterial(
  file: File,
  input: { name: string; color: string },
  requestId: string,
): Promise<{ course: StudyCourse | null; material: CourseMaterial }> {
  const rejection = precheckCourseMaterialFile(file);
  if (rejection) throw rejectionError(rejection);
  const body = new FormData();
  body.append("file", file, file.name);
  body.append("name", input.name);
  body.append("color", input.color);
  body.append("request_id", requestId);
  const response = await apiFetch(apiUrl(scopedUrl("/api/courses/import")), { method: "POST", body });
  return expectJson<{ course: StudyCourse | null; material: CourseMaterial }>(response);
}

export async function replaceCourseMaterial(
  courseId: string,
  materialId: string,
  file: File,
  expectedVersion: string,
  maxBytes?: number,
): Promise<{ material: CourseMaterial; job: MaterialJob }> {
  const path = `${base(courseId)}/${encodeURIComponent(materialId)}/original?${new URLSearchParams({ expected_version: expectedVersion })}`;
  return sendCourseMaterial(path, "PUT", file, maxBytes);
}

async function sendCourseMaterial(
  path: string,
  method: "POST" | "PUT",
  file: File,
  maxBytes?: number,
  options: CourseMaterialUploadOptions = {},
) {
  // Never transmit a file the server boundary would refuse: the rejection the
  // student sees is the same either way, and an oversized upload should not burn
  // time and bandwidth before failing.
  const rejection = precheckCourseMaterialFile(file, maxBytes, { requireFilename: method === "POST" });
  if (rejection) throw rejectionError(rejection);
  const body = new FormData();
  body.append("file", file, file.name);
  let requestPath = path;
  if (method === "POST" && options.confirmReplace === true) {
    body.append("confirm_replace", "true");
    requestPath += `${requestPath.includes("?") ? "&" : "?"}confirm_replace=true`;
  }
  const response = await apiFetch(apiUrl(requestPath), { method, body });
  return expectJson<{ material: CourseMaterial; job: MaterialJob }>(response);
}

export interface SameBytesConfirmationDetails {
  existingMaterialId: string;
  existingFilename: string;
  confirmedCount: number;
}

/** Structured 409 payload for a same-bytes upload that needs a decision. */
export function courseMaterialConfirmationFromError(error: unknown): SameBytesConfirmationDetails | null {
  if (!(error instanceof ApiError) || error.code !== "same_bytes_requires_confirmation") return null;
  const details = error.details ?? {};
  const duplicateValue = details.duplicate_material;
  const duplicate =
    duplicateValue && typeof duplicateValue === "object" && !Array.isArray(duplicateValue)
      ? duplicateValue
      : {};
  // The lane contract is flat; compatible clients may carry the same facts
  // under `needs_confirmation` + `duplicate_material`. Accept both (the server
  // now emits both) without treating one redundant spelling as a newer
  // decision than the other.
  if (details.needs_confirmation === false) return null;
  const nestedMaterialId = typeof duplicate.material_id === "string"
    ? duplicate.material_id
    : typeof duplicate.existing_material_id === "string"
      ? duplicate.existing_material_id
      : typeof duplicate.id === "string"
        ? duplicate.id
        : "";
  const existingMaterialId = typeof details.existing_material_id === "string" && details.existing_material_id
    ? details.existing_material_id
    : nestedMaterialId;
  const nestedFilename = typeof duplicate.filename === "string"
    ? duplicate.filename
    : typeof duplicate.existing_filename === "string"
      ? duplicate.existing_filename
      : "";
  const existingFilename = typeof details.existing_filename === "string" && details.existing_filename
    ? details.existing_filename
    : nestedFilename;
  const rawCount = typeof details.confirmed_count === "number"
    ? details.confirmed_count
    : typeof duplicate.confirmed_count === "number"
      ? duplicate.confirmed_count
      : typeof duplicate.confirmedCount === "number"
        ? duplicate.confirmedCount
        : 0;
  const confirmedCount = Number.isFinite(rawCount) ? Math.max(0, Math.floor(rawCount)) : 0;
  if (!existingMaterialId) return null;
  return { existingMaterialId, existingFilename, confirmedCount };
}

export async function getCourseMaterial(
  courseId: string,
  materialId: string,
): Promise<{ material: CourseMaterial; job: MaterialJob }> {
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(materialId)}`),
    { cache: "no-store" },
  );
  return expectJson<{ material: CourseMaterial; job: MaterialJob }>(response);
}

export interface PageRow {
  visual_read?: boolean;
  number: number;
  status: PageStatus;
  reason: string;
  characters: number;
  ocr: boolean;
  images: number;
  /** Mean OCR word confidence, 0-1; absent when the page needed no OCR pass. */
  ocr_confidence?: number;
}

export async function listMaterialPages(
  courseId: string,
  materialId: string,
): Promise<{ version: string; pages: PageRow[] }> {
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(materialId)}/pages`),
    { cache: "no-store" },
  );
  const payload = await expectJson<{ material_id: string; version: string; pages: PageRow[] }>(
    response,
  );
  if (payload.material_id !== materialId) throw new Error("Invalid page list receipt");
  return { version: payload.version, pages: Array.isArray(payload.pages) ? payload.pages : [] };
}

export async function getMaterialPage(
  courseId: string,
  materialId: string,
  page: number,
): Promise<{ version: string; page: CourseMaterialPage }> {
  const response = await apiFetch(
    apiUrl(
      `${base(courseId)}/${encodeURIComponent(materialId)}/pages/${page}`,
    ),
    { cache: "no-store" },
  );
  const payload = await expectJson<{ material_id: string; version: string; page: CourseMaterialPage }>(response);
  // Identical uploads can share a content hash across different files.
  if (payload.material_id !== materialId) throw new Error("Invalid material page receipt");
  return payload;
}

export async function readMaterialPageWithVision(
  courseId: string,
  materialId: string,
  page: number,
  version: string,
  visionRecipient: string,
): Promise<{ material: CourseMaterial; page: CourseMaterialPage }> {
  // Only the confirmation dialog calls this, so every request carries the
  // student's consent: the server refuses the read without it, because the
  // page image goes out to the configured vision model.
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(materialId)}/pages/${page}/vision-read`),
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version, confirmed_by_user: true, vision_recipient: visionRecipient }),
    },
  );
  return expectJson<{ material: CourseMaterial; page: CourseMaterialPage }>(response);
}

export async function materialPageAttachment(
  courseId: string,
  materialId: string,
  page: number,
  version: string,
): Promise<CoursePageAttachment> {
  const url = `${base(courseId)}/${encodeURIComponent(materialId)}/pages/${page}/image`;
  const response = await apiFetch(apiUrl(`${url}?${new URLSearchParams({ version })}`), { cache: "no-store" });
  if (!response.ok) return expectJson<never>(response);
  const filename = `page-${page}.jpg`;
  const blob = await response.blob();
  if (blob.type !== "image/jpeg" || !blob.size) throw new Error("Invalid page image");
  const file = new File([blob], filename, { type: blob.type });
  return {
    filename,
    base64: extractBase64FromDataUrl(await readFileAsDataUrl(file)),
    mimeType: file.type,
    source: { kind: "course_page_snapshot", courseId, materialId, version, page, snapshotId: randomUuid() },
  };
}

export async function retryCourseMaterial(
  courseId: string,
  materialId: string,
  vision?: { version: string; recipient: string },
): Promise<{ material: CourseMaterial; job: MaterialJob }> {
  const query = vision ? "?" + new URLSearchParams({
    use_vision: "true", version: vision.version, vision_recipient: vision.recipient,
  }) : "";
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(materialId)}/retry${query}`),
    { method: "POST" },
  );
  return expectJson<{ material: CourseMaterial; job: MaterialJob }>(response);
}

export async function deleteCourseMaterial(
  courseId: string,
  materialId: string,
): Promise<void> {
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(materialId)}`),
    { method: "DELETE" },
  );
  const receipt = await expectJson<{ deleted: string }>(response);
  if (receipt.deleted !== materialId) throw new Error("Invalid material removal receipt");
}

export async function listRemovedCourseMaterials(courseId: string, signal?: AbortSignal): Promise<CourseMaterial[]> {
  const response = await apiFetch(apiUrl(base(courseId) + "/removed"), { cache: "no-store", signal });
  const { items } = await expectJson<{ items: CourseMaterial[] }>(response);
  if (!Array.isArray(items)) throw new Error("Invalid removed materials receipt");
  return items;
}

export async function restoreCourseMaterial(courseId: string, materialId: string): Promise<CourseMaterial> {
  const response = await apiFetch(apiUrl(base(courseId) + "/" + encodeURIComponent(materialId) + "/restore"), { method: "POST" });
  const { material } = await expectJson<{ material: CourseMaterial }>(response);
  if (material?.id !== materialId || material.course_id !== courseId) throw new Error("Invalid material restoration receipt");
  return material;
}

export async function realignCourseMaterial(
  courseId: string,
  materialId: string,
): Promise<CourseMaterial> {
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(materialId)}/realign`),
    { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" },
  );
  return (await expectJson<{ material: CourseMaterial }>(response)).material;
}

export async function confirmKnowledgePoint(
  courseId: string,
  materialId: string,
  pointId: string,
  input: { confirmed: boolean; alignmentVersion: string },
): Promise<CourseMaterial> {
  const response = await apiFetch(
    apiUrl(
      `${base(courseId)}/${encodeURIComponent(materialId)}/points/${encodeURIComponent(pointId)}/confirm`,
    ),
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        confirmed: input.confirmed,
        alignment_version: input.alignmentVersion,
      }),
    },
  );
  return (await expectJson<{ material: CourseMaterial }>(response)).material;
}

/**
 * Read one quote back out of the original.
 *
 * The server re-checks the file version and the quoted characters, so a
 * `stale_evidence` answer means the card no longer matches the file on disk —
 * a state the student needs to see rather than a hidden failure.
 */
export async function readPointEvidence(
  courseId: string,
  pointId: string,
  options: { version?: string } = {},
): Promise<EvidenceReading> {
  const query = options.version
    ? `?version=${encodeURIComponent(options.version)}`
    : "";
  const response = await apiFetch(
    apiUrl(
      `/api/courses/${encodeURIComponent(courseId)}/points/${encodeURIComponent(pointId)}/evidence${query}`,
    ),
    { cache: "no-store" },
  );
  const payload = await expectJson<Omit<EvidenceReading, "evidence"> & { evidence: MaterialEvidence[] | MaterialEvidence }>(response);
  return {
    ...payload,
    evidence: Array.isArray(payload.evidence) ? payload.evidence : payload.evidence ? [payload.evidence] : [],
  };
}

// -- Course glossary ------------------------------------------------------------

export interface GlossaryTranslation {
  text: string;
  /** `original` is the bilingual pair the text itself made; `suggested` is the student's. */
  kind: "original" | "suggested";
  language: string;
  updated_at: number | null;
}

export interface GlossaryEntrySource {
  material_id: string;
  filename: string;
  material_label: string;
  point_id: string;
  page: number;
}

export interface GlossaryEntry {
  term: string;
  language: string;
  /** `derived` = read off the materials; `suggested` = entered by the student. */
  origin: "derived" | "suggested";
  sources: GlossaryEntrySource[];
  translations: GlossaryTranslation[];
}

export interface CourseGlossary {
  course_id: string;
  entries: GlossaryEntry[];
  suggested: number;
}

export async function getCourseGlossary(
  courseId: string,
): Promise<CourseGlossary> {
  const response = await apiFetch(
    apiUrl(`/api/courses/${encodeURIComponent(courseId)}/glossary`),
    { cache: "no-store" },
  );
  const payload = await expectJson<Partial<CourseGlossary>>(response);
  return {
    course_id: String(payload.course_id ?? courseId),
    entries: Array.isArray(payload.entries) ? (payload.entries as GlossaryEntry[]) : [],
    suggested: Number(payload.suggested ?? 0),
  };
}

/** Upsert one student translation; an empty `translation` deletes the suggestion. */
export async function setGlossaryTranslation(
  courseId: string,
  term: string,
  translation: string,
): Promise<CourseGlossary> {
  const response = await apiFetch(
    apiUrl(`/api/courses/${encodeURIComponent(courseId)}/glossary`),
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ term, translation }),
    },
  );
  const payload = await expectJson<Partial<CourseGlossary>>(response);
  return {
    course_id: String(payload.course_id ?? courseId),
    entries: Array.isArray(payload.entries) ? (payload.entries as GlossaryEntry[]) : [],
    suggested: Number(payload.suggested ?? 0),
  };
}
