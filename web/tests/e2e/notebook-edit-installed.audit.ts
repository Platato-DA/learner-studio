import { randomUUID } from "node:crypto";
import { writeFile } from "node:fs/promises";
import { expect, test, type APIRequestContext } from "@playwright/test";

async function seedNote(api: APIRequestContext, backend: string, suffix: string) {
  async function post<T>(path: string, data: object): Promise<T> {
    const response = await api.post(backend + path, { data });
    expect(response.ok(), path).toBe(true);
    return response.json();
  }

  const title = "课件核对笔记" + suffix;
  const body = suffix + "课原始备注";
  const { course } = await post<{ course: { id: string } }>("/api/courses", { name: "课程" + suffix });
  const { notebook } = await post<{ notebook: { id: string } }>("/api/notebooks", { name: suffix + "资料笔记本" });
  await post("/api/courses/" + course.id + "/resources", { kind: "notebook", ref_id: notebook.id });
  const { record } = await post<{ record: { id: string } }>("/api/notebooks/actions/add-record", {
    notebook_ids: [notebook.id],
    record_type: "manual",
    title,
    user_query: "",
    output: body,
    client_request_id: randomUUID(),
  });
  return { course: course.id, notebook: notebook.id, record: record.id, title, body };
}

test("edits a course note from its record button, persists the change, and keeps courses separate", async ({ page, request, baseURL }, testInfo) => {
  test.setTimeout(45_000);
  const frontend = new URL(baseURL ?? "");
  const backend = new URL(process.env.NOTEBOOK_EDIT_TEST_API ?? "");
  // The test creates disposable course data. Its launcher supplies a fresh,
  // unauthenticated runtime and both loopback origins.
  expect(frontend.origin).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/);
  expect(backend.origin).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/);
  const origins = new Set([frontend.origin, backend.origin]);
  await page.context().route("**/*", route => origins.has(new URL(route.request().url()).origin)
    ? route.continue() : route.abort());

  await page.goto("/studio/setup");
  await page.getByRole("button", { name: "简体中文", exact: true }).click();
  await page.getByRole("button", { name: "先看示例（不用模型）", exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === "/studio");

  const first = await seedNote(request, backend.origin, "甲");
  const second = await seedNote(request, backend.origin, "乙");
  const unqualified = await request.get("/learning/today", { maxRedirects: 0 });
  expect(unqualified.status()).toBe(307);
  expect(new URL(unqualified.headers().location, frontend).href).toBe(frontend.origin + "/studio");
  const qualified = await request.get("/learning/today?view=note", { maxRedirects: 0 });
  expect(qualified.status()).toBe(200);

  async function openNotebook(course: string) {
    await page.goto("/courses/" + course);
    await page.getByRole("button", { name: "笔记", exact: true }).click();
    await page.getByRole("link", { name: "打开此空间的笔记本", exact: true }).click();
    await expect(page).toHaveURL(url => url.pathname.startsWith("/notebooks"));
  }

  const responses: { path: string; type: string; status: number; location?: string }[] = [];
  page.on("response", response => {
    const url = new URL(response.url());
    if (url.pathname === "/learning/today" || (url.pathname === "/studio" && url.searchParams.has("view"))) {
      responses.push({
        path: url.pathname + url.search,
        type: response.request().resourceType(),
        status: response.status(),
        location: response.headers().location,
      });
    }
  });

  await openNotebook(first.course);
  const note = page.getByRole("button", { name: new RegExp(first.title) })
    .filter({ hasNotText: "编辑记录" }).first();
  await note.click();
  const editor = page.getByRole("textbox", { name: "笔记正文（Markdown）" });
  try {
    await page.getByRole("button", { name: "编辑记录", exact: true }).click();
    await expect(page).toHaveURL(url => url.pathname === "/learning/today" &&
      url.searchParams.get("view") === "note" && url.searchParams.get("notebook") === first.notebook &&
      url.searchParams.get("record") === first.record && url.searchParams.get("dt_workspace") === "");
    await expect(page.getByRole("heading", { name: "编辑学习笔记" })).toBeVisible();
    await expect(editor).toHaveValue(first.body);
  } finally {
    await writeFile(testInfo.outputPath("edit-route.json"), JSON.stringify({
      landed: page.url(), responses, qualifiedStatus: qualified.status(),
      unqualifiedStatus: unqualified.status(), unqualifiedDestination: unqualified.headers().location,
    }, null, 2));
  }

  const updated = "复核了第一页，这段笔记归课程甲。";
  await editor.fill(updated);
  const saving = page.waitForResponse(response =>
    response.request().method() === "PUT" &&
    new URL(response.url()).pathname === "/api/notebooks/" + first.notebook + "/records/" + first.record);
  await page.getByRole("button", { name: "保存学习笔记", exact: true }).click();
  expect((await saving).status()).toBe(200);

  await openNotebook(first.course);
  await page.reload();
  await note.click();
  await expect(page.getByText(updated, { exact: true })).toBeVisible();

  await openNotebook(second.course);
  await page.getByRole("button", { name: new RegExp(second.title) })
    .filter({ hasNotText: "编辑记录" }).first().click();
  await expect(page.getByText(second.body, { exact: true })).toBeVisible();
  await expect(page.getByText(first.title, { exact: true })).toHaveCount(0);
  await expect(page.getByText(updated, { exact: true })).toHaveCount(0);

  await openNotebook(first.course);
  await page.getByRole("link", { name: "写学习笔记", exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === "/learning/today" &&
    url.searchParams.get("view") === "note" && url.searchParams.get("notebook") === first.notebook &&
    !url.searchParams.has("record"));
  await expect(editor).toBeVisible();
  await expect(editor).toHaveValue("");
});

test("keeps a saved mistake in its workspace library and reopens the same question", async ({ page, baseURL }) => {
  const frontend = new URL(baseURL ?? "");
  expect(frontend.origin).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/);
  await page.goto("/studio/setup");
  await page.getByRole("button", { name: "简体中文", exact: true }).click();
  await page.getByRole("button", { name: "先看示例（不用模型）", exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === "/studio");

  await page.goto("/learning/practice");
  await page.getByRole("link", { name: "记错题", exact: true }).click();
  const question = "课程复习 " + randomUUID();
  await page.getByRole("textbox", { name: "题目", exact: true }).fill(question);
  await page.getByRole("textbox", { name: "订正或解题思路", exact: true }).fill("重新核对了原题。");
  const posted = page.waitForResponse(response =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/manual-study/attempts");
  await page.getByRole("button", { name: "保存练习", exact: true }).click();
  const response = await posted;
  expect(response.status()).toBe(200);
  const { exercise } = await response.json() as { exercise: { id: string } };
  await expect(page).toHaveURL(url => url.pathname === "/learning/today" &&
    url.searchParams.get("view") === "library" && url.searchParams.get("status") === "all" &&
    url.searchParams.get("dt_workspace") === "");
  await expect(page.getByText(/练习已保存/)).toBeVisible();
  const row = page.getByRole("listitem").filter({ hasText: question });
  await expect(row).toBeVisible();
  await page.reload();
  await row.getByRole("button", { name: "再次作答", exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === "/learning/today" &&
    url.searchParams.get("view") === "practice" && url.searchParams.get("exercise") === exercise.id);
  await expect(page.getByRole("textbox", { name: "题目", exact: true })).toHaveValue(question);
});
