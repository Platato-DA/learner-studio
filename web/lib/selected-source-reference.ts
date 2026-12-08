/** Parse the versioned original-text receipt, without inventing PDF pages for text. */
export interface SelectedSourceReference {
  key: string;
  filename: string;
  url: string;
  digest: string;
  quote: string;
  page: number | null;
  charStart: number;
  charEnd: number;
  lineStart: number;
  lineEnd: number;
  unitChars: number;
}

function record(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown> : null;
}
const integer = (value: unknown): value is number => Number.isSafeInteger(value);
const encode = (value: string) => encodeURIComponent(value).replace(/[!'()*]/g,
  char => `%${char.charCodeAt(0).toString(16).toUpperCase()}`);

export function selectedSourceReference(value: unknown): SelectedSourceReference | null {
  const source = record(value);
  const ref = record(source?.source_ref);
  if (!source || !ref || ref.kind !== "selected_text") return null;
  if (source.presentation && source.presentation !== "teaching" && source.presentation !== "reveal") return null;
  const { kb_ref: kb, document_key: filename, source_digest: digest, text_digest: textDigest,
    parser_signature: parser, char_start: unitStart, char_end: unitEnd } = ref;
  if (typeof kb !== "string" || !kb.trim() || typeof filename !== "string" ||
    typeof digest !== "string" || !/^[a-f0-9]{64}$/.test(digest) ||
    typeof textDigest !== "string" || !/^[a-f0-9]{64}$/.test(textDigest) ||
    typeof parser !== "string" || !parser || !integer(unitStart) || unitStart !== 0 ||
    !integer(unitEnd) || unitEnd < 1) return null;
  const parts = filename.split("/");
  if (filename.includes("\\") || filename.includes("\0") ||
    parts.some(part => !part || part === "." || part === "..")) return null;
  const pdf = /\.pdf$/i.test(filename);
  if (!pdf && !/\.(md|markdown|txt)$/i.test(filename)) return null;
  if (pdf ? !integer(ref.page_index) || ref.page_index < 0 : ref.page_index !== undefined) return null;
  const location = record(source.quote_location) ?? ref;
  const { char_start: start, char_end: end, line_start: lineStart, line_end: lineEnd } = location;
  if (!integer(start) || !integer(end) || start < 0 || end <= start || end > unitEnd ||
    !integer(lineStart) || !integer(lineEnd) || lineStart < 1 || lineEnd < lineStart) return null;
  const quote = typeof source.quote === "string" ? source.quote : "";
  if (!quote || Array.from(quote).length !== end - start) return null;
  const page = pdf ? (ref.page_index as number) + 1 : null;
  // Build from the receipt, never follow a model-authored/external source URL.
  const url = `/api/knowledge-bases/${encode(kb)}/files/${parts.map(encode).join("/")}?source_digest=${digest}`;
  return {
    key: `${kb}/${filename}:${digest}:${textDigest}:${parser}:${page ?? "text"}:${start}:${end}`,
    filename, url, digest, quote, page, charStart: start, charEnd: end,
    lineStart, lineEnd, unitChars: unitEnd,
  };
}

/** Python locators count Unicode code points; JS string offsets count UTF-16 units. */
export function locateSelectedQuote(text: string, source: SelectedSourceReference) {
  const chars = Array.from(text);
  if (chars.length !== source.unitChars ||
    chars.slice(source.charStart, source.charEnd).join("") !== source.quote) return null;
  return {
    before: chars.slice(0, source.charStart).join(""),
    exact: source.quote,
    after: chars.slice(source.charEnd).join(""),
  };
}
