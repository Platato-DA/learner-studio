import { expect, it } from "vitest";
import { locateSelectedQuote, selectedSourceReference } from "@/lib/selected-source-reference";

const prefix = "\ufeff标题\n🙂 ";
const quote = "期限为10日。";
const original = prefix + quote + "\n";
function receipt(filename = "规则.md") {
  return {
    source_ref: { kind: "selected_text", kb_ref: "课程", document_key: filename,
      source_digest: "a".repeat(64), text_digest: "b".repeat(64), parser_signature: "utf8-original/1",
      char_start: 0, char_end: Array.from(original).length, line_start: 1, line_end: 3,
      ...(filename.endsWith(".pdf") ? { page_index: 2 } : {}),
    },
    quote,
    quote_location: { char_start: Array.from(prefix).length, char_end: Array.from(prefix + quote).length, line_start: 2, line_end: 2 },
    url: "https://untrusted.invalid/ignored",
  };
}

it("binds text citations to a native versioned original and keeps Unicode positions exact", () => {
  const source = selectedSourceReference(receipt())!;
  expect(source.page).toBeNull();
  expect(source.lineStart).toBe(2);
  expect(source.url).toBe(`/api/knowledge-bases/${encodeURIComponent("课程")}/files/${encodeURIComponent("规则.md")}?source_digest=${"a".repeat(64)}`);
  expect(locateSelectedQuote(original, source)).toEqual({ before: prefix, exact: quote, after: "\n" });
  expect(locateSelectedQuote(original.replace("10", "11"), source)).toBeNull();
});

it("PDF references carry a physical page and keep repeated-page receipts distinct", () => {
  const first = receipt("rules.pdf");
  const second = { ...first, source_ref: { ...first.source_ref, page_index: 3 } };
  expect(selectedSourceReference(first)?.page).toBe(3);
  expect(selectedSourceReference(first)?.key).not.toBe(selectedSourceReference(second)?.key);
});

it("rejects invented text pages, unversioned references, traversal and invalid quote spans", () => {
  const good = receipt();
  for (const source of [
    { ...good, source_ref: { ...good.source_ref, page_index: 0 } },
    { ...good, source_ref: { ...good.source_ref, source_digest: "" } },
    { ...good, source_ref: { ...good.source_ref, document_key: "../rules.md" } },
    { ...good, source_ref: { ...good.source_ref, document_key: "/rules.md" } },
    { ...good, presentation: "denied" },
    { ...good, quote_location: { ...good.quote_location, char_end: 999 } },
    { ...good, quote: "fabricated" },
  ]) expect(selectedSourceReference(source)).toBeNull();
});
