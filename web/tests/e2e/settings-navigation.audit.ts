// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { expect, test, type Page } from "@playwright/test";
import { modelSetupV1Enabled } from "../../lib/model-setup-flag";

// All writes are intercepted. Regression coverage must never change a developer's settings.
async function mockSettings(
  page: Page,
  options: {
    savedDraft?: boolean;
    restricted?: boolean;
    offline?: boolean;
    language?: "en" | "zh";
    theme?: "light" | "dark";
  } = {},
) {
  const profile = (id: string, model: string) => ({
    id,
    name: id === "legacy" ? "My existing provider" : "Other provider",
    binding: "openai",
    base_url: "https://example.invalid/v1",
    api_key: "***",
    api_version: "2025-01-01",
    extra_headers: { "X-Custom-Header": "preserve-me" },
    api_format: "openai_chat",
    models: [
      {
        id: `${id}-model`,
        name: model,
        model,
        context_window: "128000",
        temperature: "0.37",
        custom_future_field: "keep-model-field",
      },
    ],
    custom_future_field: "keep-profile-field",
  });
  let catalog = {
    version: 1,
    connections: [
      {
        id: "saved-connection",
        name: "Existing connection",
        provider: "openai",
        api_key: "***",
        base_url: "https://example.invalid/v1",
        api_version: "",
      },
    ],
    services: Object.fromEntries(
      [
        "llm",
        "task",
        "embedding",
        "search",
        "tts",
        "stt",
        "imagegen",
        "videogen",
      ].map((service) => [
        service,
        service === "llm"
          ? {
              active_profile_id: "legacy",
              active_model_id: "legacy-model",
              profiles: [
                profile("other", "other-model"),
                profile("legacy", "existing-model"),
              ],
            }
          : { active_profile_id: null, active_model_id: null, profiles: [] },
      ]),
    ),
    custom_future_field: { preserved: true },
  };
  const original = structuredClone(catalog);
  let timeout = 321;
  let parked: any = options.savedDraft
    ? {
        version: 1,
        updated_at: "2026-09-16",
        catalog: structuredClone(catalog),
        extensions: { "chat-timeout": { chat_response_timeout: 678 } },
      }
    : null;
  if (parked)
    parked.catalog.services.llm.profiles[1].models[0].model = "parked-model";
  let failWrites = false;
  const writes: { path: string; body: any }[] = [];
  const probes: string[] = [];
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const method = request.method();
    const body = request.postDataJSON();
    if (path.includes("/test")) probes.push(path);
    const write =
      ["PUT", "POST", "DELETE", "PATCH"].includes(method) &&
      ![
        "/api/settings/model-capabilities",
        "/api/settings/test-provider",
      ].includes(path);
    if (write) {
      writes.push({ path, body });
      if (failWrites)
        return route.fulfill({
          status: 500,
          json: { detail: "Simulated save failure" },
        });
    }
    let json: any;
    if (path === "/api/auth/status")
      json = {
        enabled: !!options.restricted,
        authenticated: true,
        is_admin: !options.restricted,
        preset: options.restricted ? "learner" : null,
      };
    else if (path === "/api/settings/model-setup")
      json = {
        enabled: true,
        can_configure: !options.restricted && !options.offline,
        offline_trial: !!options.offline,
        status: options.restricted ? "permission_denied" : options.offline ? "not_configured" : "verified",
        active: options.restricted || options.offline ? null : {
          provider: "openai", provider_label: "OpenAI", profile_id: "legacy",
          model_id: "legacy-model", model: "existing-model", verification: "verified",
        },
        connections: [],
        providers: [],
      };
    else if (path === "/api/settings" || path === "/api/settings/ui")
      json = {
        ui: {
          theme: options.theme ?? "light",
          language: options.language ?? "en",
          response_language: options.language ?? "en",
          chat_response_timeout: timeout,
          code_block_theme: "github",
          code_block_show_line_numbers: true,
          code_block_wrap_long_lines: true,
        },
        ...(options.restricted || options.offline ? {} : { catalog }),
        providers: {
          llm: [
            {
              value: "openai",
              label: "OpenAI",
              base_url: "https://api.openai.com/v1",
              api_formats: ["auto", "openai_chat"],
              default_api_format: "auto",
            },
          ],
        },
        connection_targets: [],
      };
    else if (path === "/api/settings/draft") {
      if (method === "PUT")
        parked = { ...body, version: 1, updated_at: "2026-09-16" };
      if (method === "DELETE") parked = null;
      json = { draft: parked };
    } else if (path === "/api/settings/apply") {
      catalog = structuredClone(parked.catalog);
      parked = null;
      json = { catalog };
    } else if (path === "/api/settings/chat-response-timeout") {
      if (write) timeout = body.chat_response_timeout;
      json = { chat_response_timeout: timeout };
    } else if (path === "/api/settings/chat-starters")
      json = {
        settings: { trace_count: 5 },
        bounds: { trace_count: { min: 1, max: 50 } },
      };
    else if (path === "/api/system/status")
      json = { backend: { status: "online" } };
    else if (path === "/api/settings/readiness")
      json = {
        schema_version: "deeptutor.settings-readiness/v2",
        ok: true,
        summary: {},
        rows: [],
        notices: [],
      };
    else if (path.includes("llm/options")) json = { options: [] };
    else return route.fulfill({ status: 404, json: {} });
    return route.fulfill({ status: 200, json });
  });
  return {
    writes,
    probes,
    original,
    catalog: () => catalog,
    draft: () => parked,
    fail: (value: boolean) => {
      failWrites = value;
    },
  };
}

const nav = (page: Page) =>
  page.getByRole("navigation", { name: "Settings sections", exact: true });

async function openSettingsGroup(page: Page, name: string) {
  const button = nav(page).getByRole("button", { name, exact: true });
  if ((await button.getAttribute("aria-expanded")) === "false") await button.click();
}

async function openLanguageModels(page: Page) {
  if (!modelSetupV1Enabled()) {
    await openSettingsGroup(page, "Models & connections");
    await nav(page).getByRole("link", { name: "Language models", exact: true }).click();
    return;
  }
  await nav(page).getByRole("link", { name: "Models & connections", exact: true }).click();
  await page.locator("[data-settings-advanced] summary").click();
  await page.locator('[data-settings-advanced] a[href="/settings/llm"]').click();
}

test.describe("Independent settings", () => {
  test("the model rail, overview, advanced pages and search agree after navigation", async ({ page }) => {
    const state = await mockSettings(page);
    const rail = nav(page);
    const summary = page.locator("[data-model-connection-summary]");
    const advanced = page.locator("[data-settings-advanced]");
    const models = rail.getByRole("link", { name: "Models & connections", exact: true });
    await page.goto("/settings#embedding?profile=other");
    await expect(page).toHaveURL(/\/settings\/embedding\?profile=other$/);
    await expect(page.getByRole("heading", { name: "Knowledge retrieval models" })).toBeVisible();
    if (!modelSetupV1Enabled()) {
      await expect(rail.getByRole("button", { name: "Models & connections" })).toHaveAttribute("aria-expanded", "true");
      await expect(rail.getByRole("link")).toHaveCount(8);
      await expect(models).toHaveCount(0);
      await expect(summary).toHaveCount(0);
      expect(state.writes).toEqual([]);
      expect(state.probes).toEqual([]);
      return;
    }
    await expect(rail.getByRole("link")).toHaveCount(1);
    await expect(models).toHaveAttribute("aria-current", "location");
    await models.press("Enter");
    await expect(page).toHaveURL(/\/settings\/model-setup$/);
    await expect(page.locator("[data-page-container]")).toBeFocused();
    await expect(models).toHaveAttribute("aria-current", "page");
    await expect(summary).toHaveCount(1);
    await expect(summary).toContainText("OpenAI · existing-model");
    await expect(summary).toContainText("Verified");
    await expect(summary.getByRole("button", { name: "Change connection" })).toBeInViewport();
    await expect(advanced).not.toHaveAttribute("open");
    await advanced.locator("summary").press("Space");
    for (const key of ["connections", "llm", "task-models", "embedding", "search", "voice", "multimodal", "network"]) {
      const selector = 'a[href="/settings/' + key + '"]';
      await expect(rail.locator(selector)).toHaveCount(0);
      await expect(advanced.locator(selector)).toHaveCount(1);
      await expect(advanced.locator(selector)).toBeVisible();
    }
    await advanced.locator('a[href="/settings/embedding"]').click();
    await page.waitForURL("**/settings/embedding");
    await page.reload();
    await expect(page.locator('[data-settings-page="embedding"] h1')).toBeVisible();
    await expect(rail.getByRole("link")).toHaveCount(1);
    await models.click();
    await expect(summary).toBeVisible();
    await expect(advanced).not.toHaveAttribute("open");
    await page.goBack();
    await expect(page.locator('[data-settings-page="embedding"] h1')).toBeVisible();
    const input = rail.getByRole("textbox");
    await input.fill("Models & connections");
    await expect(rail.getByRole("link")).toHaveCount(1);
    await expect(models).toBeVisible();
    for (const [query, target] of [["tts", "voice"], ["imagegen", "multimodal"]]) {
      await input.fill(query);
      await expect(rail.getByRole("link")).toHaveAttribute("href", "/settings/" + target);
    }
    await input.fill("embedding");
    await rail.getByRole("link", { name: "Knowledge retrieval models" }).press("Enter");
    await expect(input).toHaveValue("");
    await expect(page.locator("[data-page-container]")).toBeFocused();
    await expect(models).toHaveAttribute("aria-current", "location");
    expect(state.catalog()).toEqual(state.original);
    expect(state.writes).toEqual([]);
    expect(state.probes).toEqual([]);
  });

  for (const mode of ["offline", "restricted"] as const) {
    test(mode + " model access has no connection action or credential guide", async ({ page }) => {
      const state = await mockSettings(page, { [mode]: true });
      await page.goto("/settings/general");
      if (modelSetupV1Enabled()) {
        await nav(page).getByRole("link", { name: "Models & connections" }).click();
        const summary = page.locator("[data-model-connection-summary]");
        await expect(summary).toContainText(mode === "offline" ? "Offline trials" : "Not permitted");
        await expect(summary.getByRole("button")).toHaveCount(0);
        await page.locator("[data-settings-advanced] summary").click();
        await expect(page.locator('main a[href="/studio/setup"], main a[href="/settings/connections"]')).toHaveCount(0);
        await expect(page.locator('main a[href="/settings/voice"]')).toBeVisible();
      }
      await expect(page.locator('input[type="password"]')).toHaveCount(0);
      expect(state.writes).toEqual([]);
      expect(state.probes).toEqual([]);
    });
  }

  test("loads existing configuration without writes, separates pages, and keeps edits across navigation", async ({
    page,
  }) => {
    const state = await mockSettings(page);
    await page.goto("/settings#llm", { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/settings\/llm(?:\?|$)/);
    await page.getByRole("button", { name: /existing-model/ }).click();
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
      "existing-model",
    );
    // Credentials now live on Providers; loading models must not expose them.
    await expect(page.locator('input[type="password"]')).toHaveCount(0);
    await expect(page.locator("[data-settings-page]")).toHaveCount(1);
    await expect(
      page.getByRole("button", { name: "Apply changes", exact: true }),
    ).toHaveCount(0);
    expect(state.writes).toEqual([]);
    await page.getByLabel("Model ID", { exact: true }).fill("updated-model");
    await openSettingsGroup(page, "Appearance & language");
    await nav(page)
      .getByRole("link", { name: "Appearance", exact: true })
      .click();
    await expect(page).toHaveURL(/\/settings\/appearance$/);
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveCount(0);
    await openLanguageModels(page);
    await page.getByRole("button", { name: /updated-model/ }).click();
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
      "updated-model",
    );
    await page.getByRole("button", { name: "Save draft", exact: true }).click();
    await expect(
      page.getByText("Draft not applied yet", { exact: true }),
    ).toBeVisible();
    expect(state.catalog()).toEqual(state.original);
    const expected = structuredClone(state.original);
    expected.services.llm.profiles[1].models[0].model = "updated-model";
    expected.services.llm.profiles[1].models[0].name = "updated-model";
    expect(state.draft().catalog).toEqual(expected);
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: /updated-model/ }).click();
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
      "updated-model",
    );
    await page
      .getByRole("button", { name: "Apply changes", exact: true })
      .click();
    await expect(
      page.getByRole("button", { name: "Apply changes", exact: true }),
    ).toHaveCount(0);
    expect(state.catalog()).toEqual(expected);
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: /updated-model/ }).click();
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
      "updated-model",
    );
    await page.screenshot({ path: "test-results/settings-models-desktop.png" });
  });

  test("preserves profile deep links and editing an inactive provider does not activate it", async ({
    page,
  }) => {
    const state = await mockSettings(page);
    await page.goto("/settings#llm?profile=other", { waitUntil: "domcontentloaded" });
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
      "other-model",
    );
    await page
      .getByLabel("Model ID", { exact: true })
      .fill("edited-inactive-model");
    await page.getByRole("button", { name: "Save draft", exact: true }).click();
    await expect(
      page.getByText("Draft not applied yet", { exact: true }),
    ).toBeVisible();
    expect(state.draft().catalog.services.llm.active_profile_id).toBe("legacy");
    expect(state.draft().catalog.services.llm.active_model_id).toBe(
      "legacy-model",
    );
    expect(state.draft().catalog.services.llm.profiles[1]).toEqual(
      state.original.services.llm.profiles[1],
    );
  });

  test("restores old drafts and preserves non-catalog edits when changing pages", async ({
    page,
  }) => {
    const state = await mockSettings(page, { savedDraft: true });
    await page.goto("/settings/starters", { waitUntil: "domcontentloaded" });
    const timeout = page.getByRole("spinbutton", { name: "Timeout (seconds)" });
    await expect(timeout).toHaveValue("678");
    await timeout.fill("789");
    await openLanguageModels(page);
    await page.getByRole("button", { name: /existing-model/ }).click();
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
      "parked-model",
    );
    await openSettingsGroup(page, "Learning preferences");
    await nav(page)
      .getByRole("link", { name: "Conversation", exact: true })
      .click();
    await expect(timeout).toHaveValue("789");
    await openSettingsGroup(page, "Appearance & language");
    await nav(page)
      .getByRole("link", { name: "Appearance", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Apply changes", exact: true })
      .click();
    await expect(
      page.getByRole("button", { name: "Apply changes", exact: true }),
    ).toHaveCount(0);
    expect(
      state.writes.find(
        (write) => write.path === "/api/settings/chat-response-timeout",
      )?.body,
    ).toEqual({ chat_response_timeout: 789 });
    await openSettingsGroup(page, "Learning preferences");
    await nav(page)
      .getByRole("link", { name: "Conversation", exact: true })
      .click();
    await expect(timeout).toHaveValue("789");
  });

  test("failed saves retain changes and returning offers to save a draft", async ({
    page,
  }) => {
    const state = await mockSettings(page);
    await page.goto("/settings/llm?profile=legacy", { waitUntil: "domcontentloaded" });
    await page.getByLabel("Model ID", { exact: true }).fill("do-not-lose-me");
    state.fail(true);
    await page
      .getByRole("button", { name: "Apply changes", exact: true })
      .click();
    await expect(page.getByText(/Could not apply:/)).toBeVisible();
    expect(state.catalog()).toEqual(state.original);
    await page
      .getByRole("button", { name: "Back to app", exact: true })
      .click();
    await page.getByRole("button", { name: "Save draft and return" }).click();
    await expect(page.getByRole("dialog").getByRole("alert")).toHaveText(
      /Could not save the draft:/,
    );
    await expect(page).toHaveURL(/\/settings\/llm(?:\?|$)/);
    await page.getByRole("button", { name: "Keep editing" }).click();
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
      "do-not-lose-me",
    );
    state.fail(false);
    await page.getByRole("button", { name: "Discard", exact: true }).click();
    await page
      .getByRole("button", { name: "Discard this draft", exact: true })
      .click();
    await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
      "existing-model",
    );
  });

  test("search reaches nested model settings and legacy links remain usable", async ({
    page,
  }) => {
    await mockSettings(page);
    await page.goto("/settings", { waitUntil: "domcontentloaded" });
    await expect(
      page.getByRole("heading", { name: "General", exact: true }),
    ).toBeVisible();
    await nav(page)
      .getByRole("textbox", { name: "Search settings" })
      .fill("embedding");
    await nav(page)
      .getByRole("link", { name: "Knowledge retrieval models", exact: true })
      .click();
    await expect(page).toHaveURL(/\/settings\/embedding$/);
    await expect(page.locator("[data-settings-page]")).toHaveCount(1);
    await page.goBack();
    await expect(page).toHaveURL(/\/settings\/general$/);
    await page.goto("/settings#about", { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/settings\/about$/);
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
  });

  test("mobile navigation and Chinese settings do not overflow", async ({
    page,
  }) => {
    await mockSettings(page, { language: "zh" });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/settings/general", { waitUntil: "domcontentloaded" });
    await expect(
      page.getByRole("heading", { name: "常规", exact: true }),
    ).toBeVisible();
    await page.screenshot({ path: "test-results/settings-general-mobile.png" });
    await page.getByRole("button", { name: "设置分区" }).click();
    const drawer = page.getByRole("dialog");
    if (modelSetupV1Enabled()) {
      await drawer.getByRole("link", { name: "模型与连接", exact: true }).press("Enter");
      await expect(drawer).toHaveCount(0);
      await expect(page.locator("[data-model-connection-summary]")).toContainText("existing-model");
      await page.locator("[data-settings-advanced] summary").click();
      await page.locator('[data-settings-advanced] a[href="/settings/llm"]').click();
    } else {
      await drawer.getByRole("button", { name: "模型与连接", exact: true }).click();
      await drawer.getByRole("link", { name: "语言模型", exact: true }).click();
    }
    await expect(page).toHaveURL(/\/settings\/llm(?:\?|$)/);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await page.getByRole("button", { name: /existing-model/ }).click();
    await expect(
      page
        .getByLabel("Model ID", { exact: true })
        .or(page.getByLabel("模型 ID", { exact: true })),
    ).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);
    await page.screenshot({ path: "test-results/settings-models-mobile.png" });
  });

  test("restricted users cannot mount protected sections via direct URLs or search", async ({
    page,
  }) => {
    const state = await mockSettings(page, { restricted: true });
    const protectedRequests: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/api/settings/chat-attachments"))
        protectedRequests.push(request.url());
    });
    await page.goto("/settings/attachments", { waitUntil: "domcontentloaded" });
    await expect(
      page.getByRole("heading", { name: "You do not have permission to open this settings page." }),
    ).toBeVisible();
    expect(protectedRequests).toEqual([]);
    await nav(page)
      .getByRole("textbox", { name: "Search settings" })
      .fill("attachments");
    await expect(
      nav(page).getByRole("link", { name: "Attachments" }),
    ).toHaveCount(0);
    expect(state.writes).toEqual([]);
  });

  test("desktop general layout has one sidebar and no catalog writes", async ({
    page,
  }) => {
    const state = await mockSettings(page, { language: "zh" });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto("/settings/general", { waitUntil: "domcontentloaded" });
    await expect(
      page.getByRole("heading", { name: "常规", exact: true }),
    ).toBeVisible();
    await expect(page.locator("aside")).toHaveCount(1);
    await page.screenshot({
      path: "test-results/settings-general-desktop.png",
    });
    expect(state.writes).toEqual([]);
  });
});

test("diagnostics target the provider being edited without changing the active choice", async ({
  page,
}) => {
  const state = await mockSettings(page);
  let diagnosticCatalog: any;
  await page.route("**/api/settings/tests/llm/start*", async (route) => {
    diagnosticCatalog = route.request().postDataJSON().catalog;
    // No real provider call: capture just the request contract.
    await route.fulfill({
      status: 400,
      json: { detail: "Test transport intentionally disabled" },
    });
  });
  await page.goto("/settings/llm?profile=other", { waitUntil: "domcontentloaded" });
  await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
    "other-model",
  );
  await page.getByRole("button", { name: "Test model", exact: true }).click();
  await expect
    .poll(() => diagnosticCatalog?.services.llm.active_profile_id)
    .toBe("other");
  expect(diagnosticCatalog.services.llm.active_model_id).toBe("other-model");
  expect(state.catalog()).toEqual(state.original);
  await expect(
    page.getByRole("button", { name: "Apply changes", exact: true }),
  ).toHaveCount(0);
});

test("a failed section save never clears the pending edits", async ({
  page,
}) => {
  const state = await mockSettings(page);
  await page.route("**/api/settings/chat-response-timeout*", (route) =>
    route.fulfill({ status: 500, json: { detail: "Save failed" } }),
  );
  await page.goto("/settings/starters", { waitUntil: "domcontentloaded" });
  const timeout = page.getByRole("spinbutton", { name: "Timeout (seconds)" });
  await expect(timeout).toHaveValue("321");
  await timeout.fill("888");
  await page
    .getByRole("button", { name: "Apply changes", exact: true })
    .click();
  await expect(page.getByText(/Could not apply:/)).toBeVisible();
  await openSettingsGroup(page, "Appearance & language");
  await nav(page)
    .getByRole("link", { name: "Appearance", exact: true })
    .click();
  await expect(page).toHaveURL(/\/settings\/appearance(?:\?|$)/);
  await openSettingsGroup(page, "Learning preferences");
  await nav(page)
    .getByRole("link", { name: "Conversation", exact: true })
    .click();
  await expect(timeout).toHaveValue("888");
  expect(state.draft().extensions["chat-timeout"]).toEqual({
    chat_response_timeout: 888,
  });
  expect(state.catalog()).toEqual(state.original);
});

test("setup links lead to providers, language models, and runtime status", async ({ page }) => {
  await mockSettings(page);
  for (const [label, destination] of [
    ["1. Connect a provider", "/settings/connections"],
    ["2. Choose a chat model", "/settings/llm"],
    ["3. Apply and check", "/settings/status"],
  ]) {
    await page.goto("/settings/general", { waitUntil: "domcontentloaded" });
    if (modelSetupV1Enabled()) await page.locator("[data-settings-advanced] summary").click();
    await page.getByRole("link", { name: new RegExp(label.replaceAll(".", "\\.")) }).click();
    await expect(page).toHaveURL(new RegExp(destination + "$"));
    await expect(page.locator("[data-settings-page]")).toHaveCount(1);
  }
});

test("provider discovery stays staged and model choices preserve existing models", async ({ page }) => {
  const state = await mockSettings(page);
  const probes: any[] = [];
  await page.route("**/api/settings/test-provider*", async route => {
    probes.push(route.request().postDataJSON());
    await route.fulfill({ json: { status: "connected", models: [{ id: "new-provider-model" }, { id: "existing-model" }] } });
  });
  await page.goto("/settings/connections?provider=llm:legacy", { waitUntil: "domcontentloaded" });
  await page.getByLabel("API key", { exact: true }).fill("new-unsaved-key");
  await page.getByRole("button", { name: "Test provider", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "2 models available" })).toBeVisible();
  expect(probes[0]).toMatchObject({ api_key: "new-unsaved-key", profile_id: "legacy", service: "llm", extra_headers: { "X-Custom-Header": "preserve-me" } });
  expect(probes[0]).not.toHaveProperty("model");
  expect(state.writes).toEqual([]);
  await openLanguageModels(page);
  await page.getByRole("button", { name: /existing-model/ }).click();
  const model = page.getByLabel("Model ID", { exact: true });
  await expect(model).toHaveValue("existing-model");
  await model.fill("new-provider");
  await page.getByRole("option", { name: "new-provider-model", exact: true }).click();
  await expect(model).toHaveValue("new-provider-model");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft not applied yet", { exact: true })).toBeVisible();
  const updated = state.draft().catalog.services.llm;
  expect(updated.active_profile_id).toBe("legacy");
  expect(updated.active_model_id).toBe("legacy-model");
  expect(updated.profiles[1].models).toHaveLength(1);
  expect(updated.profiles[1].models[0]).toEqual({ ...state.original.services.llm.profiles[1].models[0], model: "new-provider-model", name: "new-provider-model" });
  expect(updated.profiles[0]).toEqual(state.original.services.llm.profiles[0]);
  expect(state.catalog()).toEqual(state.original);
});

test("provider errors and unsupported discovery keep manual entry available", async ({ page }) => {
  await mockSettings(page);
  let status = "auth_error";
  await page.route("**/api/settings/test-provider*", route => route.fulfill({ json: { status, models: [] } }));
  await page.goto("/settings/llm?profile=legacy", { waitUntil: "domcontentloaded" });
  const probe = page.getByRole("button", { name: "Get model list", exact: true });
  await probe.click();
  await expect(page.getByRole("status").filter({ hasText: "The provider rejected these credentials." })).toBeVisible();
  status = "unavailable";
  await probe.click();
  await expect(page.getByRole("status").filter({ hasText: "This provider does not expose a model list." })).toBeVisible();
  await page.getByLabel("Model ID", { exact: true }).fill("manual-custom-id");
  await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue("manual-custom-id");
  status = "connected";
  await probe.click();
  await expect(page.getByRole("status").filter({ hasText: "0 models available" })).toBeVisible();
  await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue("manual-custom-id");
});

test("a delayed probe cannot attach results to changed credentials or another provider", async ({ page }) => {
  const state = await mockSettings(page);
  let finish: (() => void) | undefined;
  await page.route("**/api/settings/test-provider*", async route => {
    await new Promise<void>(resolve => { finish = resolve; });
    await route.fulfill({ json: { status: "connected", models: [{ id: "stale-model" }] } }).catch(() => {});
  });
  await page.goto("/settings/connections?provider=llm:legacy", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Test provider", exact: true }).click();
  await expect.poll(() => Boolean(finish)).toBe(true);
  await page.getByLabel("API key", { exact: true }).fill("changed-key");
  await page.getByRole("button", { name: /Other provider.*models/ }).click();
  await expect(page.getByRole("heading", { name: "Other provider", exact: true })).toBeVisible();
  finish!();
  await expect(page.getByRole("button", { name: "Test provider", exact: true })).toBeEnabled();
  await expect(page.getByText(/Provider connected/)).toHaveCount(0);
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft not applied yet", { exact: true })).toBeVisible();
  expect(state.draft().catalog.services.llm.profiles.every((profile: any) => !profile.discovery)).toBe(true);
});

test("dark tablet settings keep provider hierarchy and keyboard access", async ({ page }) => {
  await mockSettings(page, { theme: "dark", language: "zh" });
  await page.addInitScript(() => localStorage.setItem("deeptutor-theme", "dark"));
  await page.setViewportSize({ width: 900, height: 1100 });
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/settings/connections", { waitUntil: "domcontentloaded" });
  await expect(page.locator("html")).toHaveClass(/dark/);
  const provider = page.getByRole("button", { name: /My existing provider.*模型/ });
  await expect(provider).toHaveAttribute("aria-pressed", "false");
  await provider.focus();
  await page.keyboard.press("Enter");
  await expect(provider).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "My existing provider", exact: true })).toBeVisible();
  const other = page.getByRole("button", { name: /Other provider.*模型/ });
  await other.focus();
  await page.keyboard.press("Enter");
  await expect(other).toHaveAttribute("aria-pressed", "true");
  await expect(provider).toHaveAttribute("aria-pressed", "false");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

test("a new provider can be tested with only a key and supplies discovered model choices", async ({ page }) => {
  const state = await mockSettings(page);
  const probes: any[] = [];
  await page.route("**/api/settings/test-provider*", route => {
    probes.push(route.request().postDataJSON());
    return route.fulfill({ json: { status: "connected", models: [{ id: "chosen-model" }] } });
  });
  await page.goto("/settings/connections", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Add provider", exact: true }).click();
  const providerType = page.getByRole("radiogroup", { name: "Provider type", exact: true })
    .getByRole("radio", { name: "OpenAI", exact: true });
  await providerType.focus();
  await page.keyboard.press("Space");
  await expect(providerType).toBeChecked();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await expect(page.getByLabel("Provider URL", { exact: true })).toHaveValue("");
  await page.getByLabel("API key", { exact: true }).fill("new-key");
  await page.getByRole("button", { name: "Test provider", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "1 models available" })).toBeVisible();
  expect(probes[0]).toMatchObject({ api_key: "new-key", base_url: "https://api.openai.com/v1" });
  await page.getByRole("region", { name: "Provider settings" }).getByRole("link", { name: "Language models", exact: true }).click();
  await page.getByRole("button", { name: "Add model", exact: true }).click();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  const model = page.getByLabel("Model ID", { exact: true });
  await model.fill("chosen");
  await page.getByRole("option", { name: "chosen-model", exact: true }).click();
  await expect(model).toHaveValue("chosen-model");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft not applied yet", { exact: true })).toBeVisible();
  const llm = state.draft().catalog.services.llm;
  expect(llm.active_profile_id).toBe("legacy");
  expect(llm.active_model_id).toBe("legacy-model");
  expect(llm.profiles.slice(0, 2)).toEqual(state.original.services.llm.profiles);
  expect(llm.profiles[2].models).toHaveLength(1);
  expect(llm.profiles[2].models[0].model).toBe("chosen-model");
});
