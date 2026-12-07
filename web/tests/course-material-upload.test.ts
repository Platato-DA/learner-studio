import test from "node:test";
import assert from "node:assert/strict";

import {
  COURSE_MATERIAL_MAX_BYTES,
  courseFileRejectionFromError,
  courseMaterialConfirmationFromError,
  precheckCourseMaterialFile,
  replaceCourseMaterial,
  safeFilename,
  uploadCourseMaterial,
} from "../lib/course-materials-api";

function makeFile(name: string, size: number): File {
  // Only the byte length matters for the boundary; allocating a real buffer of
  // exactly `size` bytes keeps `file.size` honest.
  return new File([new Uint8Array(size)], name, { type: "application/pdf" });
}

// -- shared constant ----------------------------------------------------------

test("the shared ceiling is exactly 25 MiB (26,214,400 bytes)", () => {
  assert.equal(COURSE_MATERIAL_MAX_BYTES, 25 * 1024 * 1024);
  assert.equal(COURSE_MATERIAL_MAX_BYTES, 26_214_400);
});

// -- precheck boundary ----------------------------------------------------------

test("precheck passes 26,214,399 bytes", () => {
  assert.equal(precheckCourseMaterialFile(makeFile("a.pdf", 26_214_399)), null);
});

test("precheck passes exactly 26,214,400 bytes", () => {
  assert.equal(precheckCourseMaterialFile(makeFile("a.pdf", 26_214_400)), null);
});

test("precheck rejects 26,214,401 bytes as file_too_large before transmit", () => {
  const rejection = precheckCourseMaterialFile(makeFile("a.pdf", 26_214_401));
  assert.equal(rejection?.code, "file_too_large");
  assert.equal(rejection?.suffix, ".pdf");
});

// -- precheck type/empty rules mirror the server order -------------------------

test("precheck rejects unsupported types with the suffix as a parameter", () => {
  const rejection = precheckCourseMaterialFile(makeFile("slides.key", 10));
  assert.equal(rejection?.code, "unsupported_file_type");
  assert.equal(rejection?.suffix, ".key");
});

test("precheck rejects legacy office types with their conversion target", () => {
  assert.deepEqual(precheckCourseMaterialFile(makeFile("deck.ppt", 10)), {
    code: "legacy_file_type",
    suffix: ".ppt",
    target: ".pptx",
  });
  assert.deepEqual(precheckCourseMaterialFile(makeFile("notes.doc", 10)), {
    code: "legacy_file_type",
    suffix: ".doc",
    target: ".docx",
  });
});

test("precheck accepts every supported extension and rejects empty files", () => {
  for (const ext of [".pdf", ".docx", ".pptx", ".md", ".markdown", ".txt"]) {
    assert.equal(precheckCourseMaterialFile(makeFile(`ok${ext}`, 10)), null, ext);
    const empty = precheckCourseMaterialFile(makeFile(`empty${ext}`, 0));
    assert.equal(empty?.code, "empty_file", ext);
  }
  // Case-insensitive suffixes, as on the server.
  assert.equal(precheckCourseMaterialFile(makeFile("OK.PDF", 10)), null);
});

// -- the upload never transmits a refused file ---------------------------------

test("uploadCourseMaterial throws before fetch for an oversized file", async () => {
  let fetches = 0;
  const original = globalThis.fetch;
  globalThis.fetch = (() => {
    fetches += 1;
    return Promise.reject(new Error("must not be called"));
  }) as typeof fetch;
  try {
    await assert.rejects(
      uploadCourseMaterial("course-1", makeFile("huge.pdf", 26_214_401)),
      (error: unknown) => {
        const rejection = courseFileRejectionFromError(error);
        assert.equal(rejection?.code, "file_too_large");
        return true;
      },
    );
    assert.equal(fetches, 0, "an oversized file must never hit the network");
  } finally {
    globalThis.fetch = original;
  }
});

test("replaceCourseMaterial throws before fetch for an unsupported file", async () => {
  let fetches = 0;
  const original = globalThis.fetch;
  globalThis.fetch = (() => {
    fetches += 1;
    return Promise.reject(new Error("must not be called"));
  }) as typeof fetch;
  try {
    await assert.rejects(
      replaceCourseMaterial("course-1", "material-1", makeFile("slides.key", 10), "v".padEnd(64, "0")),
    );
    assert.equal(fetches, 0);
  } finally {
    globalThis.fetch = original;
  }
});

// -- server rejection detail maps back onto the same codes ----------------------

test("a structured server rejection surfaces the machine code and params", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = (() =>
    Promise.resolve(
      new Response(
        JSON.stringify({
          detail: {
            code: "file_too_large",
            message: "File is larger than 25 MiB.",
            max_bytes: 26_214_400,
          },
        }),
        { status: 400, headers: { "Content-Type": "application/json" } },
      ),
    )) as typeof fetch;
  try {
    await assert.rejects(
      uploadCourseMaterial("course-1", makeFile("small.pdf", 10)),
      (error: unknown) => {
        const rejection = courseFileRejectionFromError(error);
        assert.equal(rejection?.code, "file_too_large");
        return true;
      },
    );
  } finally {
    globalThis.fetch = original;
  }
});


test("safeFilename preserves a supported extension while truncating a long stem", () => {
  const name = `${"机器学习期末复习讲义".repeat(20)}.pdf`;
  const cleaned = safeFilename(name);
  assert.equal(Array.from(cleaned).length, 180);
  assert.ok(cleaned.endsWith(".pdf"));
  assert.equal(precheckCourseMaterialFile(makeFile(cleaned, 10)), null);
  assert.ok(safeFilename(`${"资料".repeat(100)}.markdown`).endsWith(".markdown"));
});

test("confirmed same-bytes retry sends confirm_replace without re-encoding the file", async () => {
  const original = globalThis.fetch;
  const seenBodies: FormData[] = [];
  globalThis.fetch = ((_input: unknown, init?: RequestInit) => {
    seenBodies.push(init?.body as FormData);
    return Promise.resolve(new Response(JSON.stringify({ material: { id: "cm_1" }, job: { task_id: "job" } }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }));
  }) as typeof fetch;
  try {
    await uploadCourseMaterial("course-1", makeFile("renamed.pdf", 10), undefined, { confirmReplace: true });
    const seenBody = seenBodies[0];
    assert.equal(seenBody.get("confirm_replace"), "true");
    assert.ok(seenBody.get("file") instanceof File);
  } finally {
    globalThis.fetch = original;
  }
});

test("structured same-bytes conflict exposes filename and protected confirmation count", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = (() => Promise.resolve(new Response(JSON.stringify({
    detail: {
      code: "same_bytes_requires_confirmation",
      message: "confirm",
      needs_confirmation: true,
      duplicate_material: {
        id: "cm_existing",
        material_id: "cm_existing",
        filename: "原讲义.pdf",
        confirmed_count: 2,
      },
      existing_material_id: "cm_existing",
      existing_filename: "原讲义.pdf",
      confirmed_count: 2,
    },
  }), { status: 409, headers: { "Content-Type": "application/json" } }))) as typeof fetch;
  try {
    await assert.rejects(uploadCourseMaterial("course-1", makeFile("renamed.pdf", 10)), (error: unknown) => {
      assert.deepEqual(courseMaterialConfirmationFromError(error), {
        existingMaterialId: "cm_existing",
        existingFilename: "原讲义.pdf",
        confirmedCount: 2,
      });
      return true;
    });
  } finally {
    globalThis.fetch = original;
  }
});

test("nested needs_confirmation/duplicate_material conflict remains readable", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = (() => Promise.resolve(new Response(JSON.stringify({
    detail: {
      code: "same_bytes_requires_confirmation",
      message: "confirm",
      needs_confirmation: true,
      duplicate_material: {
        id: "cm_legacy",
        filename: "已保存课件.pdf",
        confirmed_count: 3,
      },
    },
  }), { status: 409, headers: { "Content-Type": "application/json" } }))) as typeof fetch;
  try {
    await assert.rejects(uploadCourseMaterial("course-1", makeFile("renamed.pdf", 10)), (error: unknown) => {
      assert.deepEqual(courseMaterialConfirmationFromError(error), {
        existingMaterialId: "cm_legacy",
        existingFilename: "已保存课件.pdf",
        confirmedCount: 3,
      });
      return true;
    });
  } finally {
    globalThis.fetch = original;
  }
});
