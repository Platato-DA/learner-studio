// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import { createRequire } from 'node:module';
import path from 'node:path';

const require = createRequire(new URL('../web/package.json', import.meta.url));
let chromium;
try {
  ({ chromium } = require('@playwright/test'));
} catch (error) {
  console.error(`Unable to load @playwright/test from web/node_modules: ${error.message}`);
  process.exit(2);
}

const PDF_NAME = '现场 读取.pdf';
const MARKDOWN_NAME = '课程 笔记.md';
const PDF_MARKER = 'Learner Studio smoke PDF page one has readable text.';
const MARKDOWN_MARKER = 'MARKDOWN_SMOKE_MARKER';
const TASK_TITLE = 'Windows 打包验证任务';
const VALID_TASK_DATE = '2027-03-15';
const INVALID_TASK_DATE = '2101-01-01';
const DRAFT_TEXT = '断网恢复草稿：Windows 打包验证。';

function parseArgs(argv) {
  const result = {};
  for (let index = 0; index < argv.length; index += 1) {
    const key = argv[index];
    if (!key.startsWith('--')) throw new Error(`Unexpected argument: ${key}`);
    const name = key.slice(2);
    const value = argv[index + 1];
    if (!value || value.startsWith('--')) throw new Error(`Missing value for --${name}`);
    result[name] = value;
    index += 1;
  }
  return result;
}

function failUsage(message) {
  console.error(message);
  console.error('Usage: node scripts/smoke_windows_packaged_e2e.mjs --ready-file <ready.json> [--evidence-dir <dir>] [--materials-dir <dir>] [--channel <channel>]');
  console.error('The packaged Windows wrapper supplies the two directories and channel through LEARNER_STUDIO_E2E_* environment variables.');
  process.exit(2);
}

function delay(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function waitFor(check, { timeoutMs = 15000, intervalMs = 250, description }) {
  const deadline = Date.now() + timeoutMs;
  let lastError = null;
  for (;;) {
    try {
      const value = await check();
      if (value) return value;
    } catch (error) {
      lastError = error;
    }
    if (Date.now() >= deadline) break;
    await delay(intervalMs);
  }
  const detail = lastError ? ` Last error: ${lastError.message}` : '';
  throw new Error(`Timed out waiting for ${description}.${detail}`);
}

function pathname(url) {
  try {
    return new URL(url).pathname;
  } catch {
    return '';
  }
}

function compact(value, limit = 1200) {
  const text = String(value ?? '');
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

let bootstrapToken = '';
function redactText(value) {
  let text = String(value ?? '');
  if (bootstrapToken) text = text.split(bootstrapToken).join('<redacted-token>');
  text = text.replace(/([?&](?:token|api_key|key|access_token)=)[^&\s"'\]]+/gi, '$1<redacted>');
  text = text.replace(/(bootstrap_url["'\s:=]+)[^,\s\}\]]+/gi, '$1<redacted>');
  return text;
}

function scrubText(value) {
  return compact(redactText(value), 2000);
}

function scrubUrl(value) {
  try {
    const url = new URL(value);
    for (const key of Array.from(url.searchParams.keys())) {
      if (/^(token|api_key|key|access_token)$/i.test(key)) url.searchParams.set(key, '<redacted>');
    }
    return scrubText(url.toString());
  } catch {
    return scrubText(value);
  }
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function isLoopbackHttp(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'http:' && ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(url.hostname);
  } catch {
    return false;
  }
}

function validateReadyPayload(payload) {
  for (const field of ['url', 'bootstrap_url', 'backend_url']) {
    assert(typeof payload[field] === 'string' && isLoopbackHttp(payload[field]), `ready.${field} is not a loopback HTTP URL`);
  }
  const bootstrap = new URL(payload.bootstrap_url);
  assert(bootstrap.pathname === '/api/auth/local-bootstrap', 'ready.bootstrap_url has an unexpected path');
  bootstrapToken = bootstrap.searchParams.get('token') || '';
  assert(bootstrapToken.length >= 32, 'ready.bootstrap_url does not carry a bootstrap token');
  assert(Number(payload.frontend_port) === Number(new URL(payload.url).port), 'ready frontend port mismatch');
  assert(Number(payload.backend_port) === Number(new URL(payload.backend_url).port), 'ready backend port mismatch');
  assert(Number(payload.launcher_pid) > 0, 'ready launcher pid is invalid');
  assert(Number(payload.pids?.backend) > 0 && Number(payload.pids?.frontend) > 0, 'ready child pids are invalid');
}

const args = parseArgs(process.argv.slice(2));
const evidenceArg = args['evidence-dir'] || process.env.LEARNER_STUDIO_E2E_EVIDENCE_DIR || '';
const materialsArg = args['materials-dir'] || process.env.LEARNER_STUDIO_E2E_MATERIALS_DIR || '';
if (!args['ready-file'] || !evidenceArg || !materialsArg) {
  failUsage('Missing required arguments.');
}

const readyFile = path.resolve(args['ready-file']);
const evidenceDir = path.resolve(evidenceArg);
const materialsDir = path.resolve(materialsArg);
const channel = args.channel || process.env.LEARNER_STUDIO_E2E_CHANNEL || (process.platform === 'win32' ? 'msedge' : '');
const pdfPath = path.join(materialsDir, PDF_NAME);
const markdownPath = path.join(materialsDir, MARKDOWN_NAME);
for (const file of [readyFile, pdfPath, markdownPath]) {
  if (!fs.existsSync(file)) failUsage(`Required input is missing: ${file}`);
}

const ready = readJson(readyFile);
validateReadyPayload(ready);
const origin = new URL(ready.url).origin;
const appUrl = target => new URL(target, origin).toString();
const summaryPath = path.join(evidenceDir, 'e2e-summary.json');
const summary = {
  schema: 1,
  startedAt: new Date().toISOString(),
  browser: { engine: 'chromium', channel: channel || 'bundled' },
  steps: [],
  artifacts: [],
  errors: [],
  ok: false,
};
const flow = { courseId: '', materials: [] };
let page = null;
let context = null;
let browser = null;
let currentStep = 'launch';
let offlineActive = false;
let offlineIgnoreUntil = 0;
const watchdog = setTimeout(() => {
  summary.ok = false;
  summary.failure = {
    step: currentStep,
    message: 'Packaged browser E2E exceeded its ten-minute watchdog timeout.',
    at: new Date().toISOString(),
  };
  summary.finishedAt = new Date().toISOString();
  try {
    fs.mkdirSync(evidenceDir, { recursive: true });
    fs.writeFileSync(summaryPath, `${redactText(JSON.stringify(summary, null, 2))}\n`, 'utf8');
  } finally {
    try {
      browser?.process()?.kill();
    } catch {
    }
    process.exit(4);
  }
}, 10 * 60 * 1000);
watchdog.unref();

function recordProblem(type, message, url = '') {
  if (summary.errors.length >= 100) return;
  summary.errors.push({
    step: currentStep,
    type,
    message: scrubText(message),
    ...(url ? { url: scrubUrl(url) } : {}),
    at: new Date().toISOString(),
  });
}

async function writeSummary() {
  await fsp.mkdir(evidenceDir, { recursive: true });
  summary.finishedAt = new Date().toISOString();
  const serialized = redactText(JSON.stringify(summary, null, 2));
  await fsp.writeFile(summaryPath, `${serialized}\n`, 'utf8');
}

async function captureScreenshot(name) {
  assert(page, `Cannot capture ${name} before the browser page exists`);
  await page.screenshot({ path: path.join(evidenceDir, name), fullPage: true });
  if (!summary.artifacts.some(item => item.file === name)) {
    summary.artifacts.push({ file: name, kind: 'screenshot' });
  }
}

async function captureFailure(stepId) {
  if (!page) return;
  const name = `failure-${stepId}.png`;
  try {
    await captureScreenshot(name);
  } catch (error) {
    recordProblem('diagnostics', `failure screenshot failed: ${error.message}`);
  }
}

async function runStep(id, title, screenshotName, body) {
  currentStep = id;
  const started = Date.now();
  const errorStart = summary.errors.length;
  const record = {
    id,
    title,
    status: 'running',
    startedAt: new Date().toISOString(),
    url: '',
    errors: [],
  };
  summary.steps.push(record);
  await writeSummary();
  try {
    await body();
    const stepErrors = summary.errors.slice(errorStart);
    if (stepErrors.length) {
      throw new Error(`${stepErrors.length} browser console/page/HTTP error(s) were observed during ${id}`);
    }
    if (screenshotName) await captureScreenshot(screenshotName);
    record.status = 'passed';
  } catch (error) {
    record.status = 'failed';
    record.error = scrubText(error.stack || error.message || error);
    await captureFailure(id);
    throw error;
  } finally {
    record.durationMs = Date.now() - started;
    record.url = page ? scrubUrl(page.url()) : '';
    record.errors = summary.errors.slice(errorStart);
    await writeSummary();
  }
}

async function fetchJson(apiPath) {
  return page.evaluate(async target => {
    const response = await fetch(target, { credentials: 'include', cache: 'no-store' });
    const text = await response.text();
    let body = null;
    try { body = JSON.parse(text); } catch { }
    return { status: response.status, body, text: body ? '' : text.slice(0, 400) };
  }, apiPath);
}

function materialReadable(material) {
  const counts = material?.counts || {};
  return Number(material?.page_count) > 0 && Number(counts.available || 0) + Number(counts.partial || 0) > 0;
}

async function materialSnapshot(courseId) {
  const response = await fetchJson(`/api/courses/${encodeURIComponent(courseId)}/materials`);
  if (response.status !== 200 || !Array.isArray(response.body?.materials)) {
    throw new Error(`materials API returned HTTP ${response.status}`);
  }
  return response.body.materials;
}

async function expectVisible(locator, description, timeout = 15000) {
  try {
    await locator.waitFor({ state: 'visible', timeout });
  } catch (error) {
    throw new Error(`${description} was not visible: ${error.message}`);
  }
}

async function stepFirstStartCanvas() {
  await page.goto(ready.bootstrap_url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await waitFor(
    () => pathname(page.url()) === '/studio' || pathname(page.url()) === '/studio/setup',
    {
      timeoutMs: 20000,
      description: 'the first-run canvas or legacy setup route after local bootstrap',
    }
  );
  if (pathname(page.url()) === '/studio/setup') {
    await page.getByRole('button', { name: '简体中文', exact: true }).click();
    await page.getByRole('button', { name: '先看示例（不用模型）', exact: true }).click();
    await waitFor(() => pathname(page.url()) === '/studio', {
      timeoutMs: 30000,
      description: 'the study canvas after sample setup',
    });
  } else {
    // A fresh desktop home persists interface language "en" and the app
    // shell adopts it, so switch deterministically to Simplified Chinese:
    // persist it server-side and in this browser, then reload /studio.
    const switched = await page.evaluate(async () => {
      const response = await fetch('/api/settings/language', {
        method: 'PUT',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ language: 'zh' }),
      });
      if (!response.ok) return { status: response.status, uiLanguage: null };
      localStorage.setItem('deeptutor-language', 'zh');
      const uiResponse = await fetch('/api/settings/ui', {
        credentials: 'include',
        cache: 'no-store',
      });
      const ui = uiResponse.ok ? await uiResponse.json() : {};
      return { status: response.status, uiLanguage: ui.language ?? null };
    });
    assert(
      switched.status === 200 && switched.uiLanguage === 'zh',
      `switching the UI language to zh failed: HTTP ${switched.status}, ui language ${switched.uiLanguage}`
    );
    await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
    await waitFor(() => pathname(page.url()) === '/studio', {
      timeoutMs: 30000,
      description: 'the study canvas after switching the UI language to zh',
    });
    await expectVisible(
      page.getByRole('button', { name: /导入(第一份)?课件/ }).first(),
      'Chinese courseware import button after language switch',
      30000
    );
  }
  await expectVisible(page.locator('[data-canvas-hero]'), 'first-start canvas hero', 30000);
  await expectVisible(page.locator('.studio-desktop-tabs'), 'desktop study navigation', 15000);
  const navLinks = await page.locator('.studio-desktop-tabs a').count();
  assert(navLinks >= 3, `desktop study navigation should expose at least three destinations, got ${navLinks}`);
}

async function stepImportChineseMaterials() {
  const examplesDialog = page.getByRole('dialog', { name: '示例学习空间', exact: true });
  if (await examplesDialog.isVisible().catch(() => false)) {
    await page.keyboard.press('Escape');
    await examplesDialog.waitFor({ state: 'hidden', timeout: 10000 });
  }
  const importButton = page.getByRole('button', { name: /导入(第一份)?课件/ }).first();
  await expectVisible(importButton, 'courseware import button');
  await importButton.click();
  const fileInput = page.locator('input[aria-label="选择课件文件"]').first();
  await fileInput.waitFor({ state: 'attached', timeout: 10000 });
  await fileInput.setInputFiles([pdfPath, markdownPath]);

  const courseId = await waitFor(() => {
    const match = pathname(page.url()).match(/^\/courses\/([^/?#]+)\/?$/);
    return match ? decodeURIComponent(match[1]) : false;
  }, { timeoutMs: 120000, description: 'navigation to the imported course' });
  flow.courseId = courseId;

  const result = await waitFor(async () => {
    const materials = await materialSnapshot(courseId);
    const expected = [PDF_NAME, MARKDOWN_NAME].map(name => materials.find(material => material.filename === name));
    if (expected.some(material => !material)) return false;
    const failed = expected.filter(material => material.status === 'failed' || material.status === 'interrupted');
    if (failed.length) {
      return { failed: failed.map(material => `${material.filename}:${material.status}:${material.reason || ''}`) };
    }
    if (expected.some(material => material.status === 'queued' || material.status === 'parsing')) return false;
    return expected.every(materialReadable) ? { materials } : false;
  }, { timeoutMs: 240000, intervalMs: 1000, description: 'PDF and Markdown parsing to become readable' });
  assert(!result.failed, `course material parsing failed: ${result.failed?.join('; ')}`);
  flow.materials = result.materials;

  await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
  for (const name of [PDF_NAME, MARKDOWN_NAME]) {
    await expectVisible(page.getByText(name, { exact: false }).first(), `${name} after hard refresh`, 30000);
  }
  const reloaded = await materialSnapshot(courseId);
  for (const name of [PDF_NAME, MARKDOWN_NAME]) {
    const material = reloaded.find(item => item.filename === name);
    assert(material && materialReadable(material), `${name} is not durable and readable after hard refresh`);
  }
  flow.materials = reloaded;
}

async function stepOriginalAndCitationPreview() {
  const citationRegion = page.locator('aside[aria-label="第一条引文"]');
  await expectVisible(citationRegion, 'first citation card', 60000);
  await citationRegion.getByRole('button', { name: '查看原页', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '原件', exact: true }).last();
  await expectVisible(dialog, 'original citation preview dialog');
  await waitFor(async () => {
    const text = await dialog.innerText().catch(() => '');
    return text.includes(PDF_MARKER) || text.includes(MARKDOWN_MARKER);
  }, { timeoutMs: 30000, description: 'citation preview text to load' });
  const dialogText = await dialog.innerText();
  assert(!dialogText.includes('�'), 'citation preview contains mojibake replacement characters');
  const download = dialog.getByRole('link', { name: '下载原件', exact: true });
  await expectVisible(download, 'download-original link in citation preview');
  const href = await download.getAttribute('href');
  assert(href && href.includes('/api/courses/') && href.includes('/original?'), `unexpected original URL: ${scrubUrl(href)}`);

  const pdf = flow.materials.find(material => material.filename === PDF_NAME);
  assert(pdf, 'PDF material metadata is missing');
  const originalPath = `/api/courses/${encodeURIComponent(flow.courseId)}/materials/${encodeURIComponent(pdf.id)}/original?version=${encodeURIComponent(pdf.version)}`;
  const originalCheck = await page.evaluate(async target => {
    const response = await fetch(target, { credentials: 'include', cache: 'no-store' });
    const bytes = new Uint8Array(await response.arrayBuffer()).slice(0, 5);
    return {
      status: response.status,
      contentType: response.headers.get('content-type') || '',
      head: Array.from(bytes, byte => String.fromCharCode(byte)).join(''),
    };
  }, originalPath);
  assert(originalCheck.status === 200, `PDF original endpoint returned HTTP ${originalCheck.status}`);
  assert(originalCheck.head === '%PDF-', `PDF original endpoint did not return PDF bytes (head ${originalCheck.head})`);
  assert(!originalCheck.contentType.includes('text/html'), 'PDF original endpoint returned HTML instead of the original file');
}

async function stepTaskDateValidationAndReadback() {
  await page.goto(appUrl('/tasks'), { waitUntil: 'domcontentloaded', timeout: 60000 });
  const goalInput = page.locator('#studio-new-goal');
  const newTaskButton = page.getByRole('button', { name: '新任务', exact: true });
  await waitFor(async () => {
    if (await goalInput.isVisible().catch(() => false)) return true;
    if (await newTaskButton.isVisible().catch(() => false)) {
      await newTaskButton.click({ timeout: 2000 }).catch(() => {});
      return goalInput.isVisible().catch(() => false);
    }
    return false;
  }, { timeoutMs: 30000, description: 'the task composer to open' });
  await expectVisible(goalInput, 'new task goal input');
  await goalInput.fill(TASK_TITLE);
  const dateInput = page.locator('input[type="date"][max="2100-12-31"]').first();
  if (!await dateInput.isVisible().catch(() => false)) {
    await page.locator('summary').filter({ hasText: '日期与下一步' }).first().click();
  }
  await expectVisible(dateInput, 'task deadline date input');

  let createPosts = 0;
  const countCreatePost = request => {
    try {
      if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/task-board/cards') createPosts += 1;
    } catch { }
  };
  page.on('request', countCreatePost);
  try {
    await dateInput.fill(INVALID_TASK_DATE);
    await expectVisible(page.getByRole('alert').filter({ hasText: '年份需在 2000 至 2100 年之间，请选择有效日期。' }), 'invalid-date alert');
    const beforeInvalidSubmit = createPosts;
    await page.getByRole('button', { name: '创建学习任务', exact: true }).click();
    await page.waitForTimeout(700);
    assert(createPosts === beforeInvalidSubmit, 'invalid task date was submitted to the task-board API');
    assert(!/^\/tasks\/[^/?#]+/.test(pathname(page.url())), 'invalid task date navigated to a task detail page');

    await dateInput.fill(VALID_TASK_DATE);
    const createResponse = page.waitForResponse(response => {
      try {
        return response.request().method() === 'POST' && new URL(response.url()).pathname === '/api/task-board/cards' && response.status() === 201;
      } catch {
        return false;
      }
    }, { timeout: 30000 });
    await page.getByRole('button', { name: '创建学习任务', exact: true }).click();
    await createResponse;
  } finally {
    page.off('request', countCreatePost);
  }

  await waitFor(() => /^\/tasks\/[^/?#]+/.test(pathname(page.url())), {
    timeoutMs: 30000,
    description: 'navigation to the created task detail page',
  });
  await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
  const detailDate = page.locator('input[type="date"][max="2100-12-31"]').first();
  await waitFor(async () => await detailDate.inputValue() === VALID_TASK_DATE, {
    timeoutMs: 30000,
    description: 'the valid task date to round-trip after hard refresh',
  });
  const detailTitle = page.getByLabel(/今天想推进什么/);
  await expectVisible(detailTitle, 'created task title after hard refresh', 15000);
  assert(await detailTitle.inputValue() === TASK_TITLE, 'created task title did not round-trip after hard refresh');
}

async function stepOfflineDraftRecovery() {
  await page.goto(appUrl('/chat?scope=general&from=studio'), { waitUntil: 'domcontentloaded', timeout: 60000 });
  const modelNotice = page.locator('[data-model-setup-notice]');
  await expectVisible(modelNotice, 'missing-model setup notice', 45000);
  const configureLink = modelNotice.getByRole('link', { name: '去配置模型', exact: true });
  await expectVisible(configureLink, 'model setup link in missing-model notice');
  const composer = page.getByRole('textbox', { name: /问学习助手|Ask your study assistant/i });
  await expectVisible(composer, 'studio chat composer');
  const composerRoot = composer.locator('xpath=./ancestor::div[contains(@class, "max-w-[960px]")][1]');
  const sendButton = composerRoot.getByRole('button', { name: '发送', exact: true }).last();
  await composer.fill(DRAFT_TEXT);
  await expectVisible(sendButton, 'missing-model blocked send button', 15000);
  await composerRoot.locator('span[role="tooltip"]').filter({ hasText: '先配置模型才能发送。' }).waitFor({ state: 'attached', timeout: 10000 });
  await page.waitForTimeout(700);
  await sendButton.click();
  await expectVisible(modelNotice.getByText('先配置模型才能发送，草稿已保留。'), 'missing-model draft-preservation notice', 10000);
  assert(await composer.inputValue() === DRAFT_TEXT, 'missing-model send attempt cleared the studio draft');
  const modelDialog = page.getByRole('dialog', { name: '连接学习助手', exact: true });
  await expectVisible(modelDialog, 'on-demand model connection dialog after blocked send', 30000);
  assert(pathname(page.url()) === '/chat', `blocked send left /chat for ${pathname(page.url())}`);
  const dismissButton = modelDialog.getByRole('button', { name: '稍后再说', exact: true });
  await expectVisible(dismissButton, 'model connection dialog dismiss button', 30000);
  await dismissButton.click();
  await modelDialog.waitFor({ state: 'hidden', timeout: 10000 });
  assert(pathname(page.url()) === '/chat', `dismissing the model dialog left /chat for ${pathname(page.url())}`);
  assert(await composer.inputValue() === DRAFT_TEXT, 'dismissing the model dialog cleared the studio draft');

  await configureLink.click();
  await expectVisible(modelDialog, 'on-demand model connection dialog after configure link', 30000);
  assert(pathname(page.url()) === '/chat', `configure link left /chat for ${pathname(page.url())}`);
  await expectVisible(dismissButton, 'model connection dialog dismiss button after configure link', 30000);
  await dismissButton.click();
  await modelDialog.waitFor({ state: 'hidden', timeout: 10000 });
  assert(pathname(page.url()) === '/chat', `dismissing the reopened model dialog left /chat for ${pathname(page.url())}`);
  assert(await composer.inputValue() === DRAFT_TEXT, 'reopening and dismissing the model dialog cleared the studio draft');

  offlineActive = true;
  offlineIgnoreUntil = Date.now() + 5000;
  await context.setOffline(true);
  await page.waitForFunction(() => navigator.onLine === false, null, { timeout: 10000 });
  await page.waitForTimeout(250);
  await expectVisible(sendButton, 'offline-blocked send button', 20000);
  await sendButton.click();
  await expectVisible(page.locator('.dt-toast').filter({ hasText: '当前离线，消息未发送；草稿已保留，联网后即可发送。' }), 'offline send-blocked hint');
  assert(await composer.inputValue() === DRAFT_TEXT, 'offline send attempt cleared the studio draft');
  assert(await page.locator('[data-submission-error="true"]').count() === 0, 'offline send attempt produced a submission failure banner');
  await expectVisible(page.locator('[data-studio-chat]'), 'studio chat workspace after blocked offline send');

  await context.setOffline(false);
  offlineActive = false;
  offlineIgnoreUntil = Date.now() + 3000;
  await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
  await expectVisible(page.locator('[data-studio-chat]'), 'studio chat workspace after online hard refresh', 30000);
  await expectVisible(composer, 'studio chat composer after online hard refresh', 15000);
  await waitFor(async () => await composer.inputValue() === DRAFT_TEXT, {
    timeoutMs: 20000,
    description: 'the unsent studio draft after offline/online hard refresh',
  });
  await expectVisible(modelNotice, 'missing-model notice after online hard refresh', 30000);
}

async function main() {
  await fsp.mkdir(evidenceDir, { recursive: true });
  const launchOptions = { headless: true };
  if (channel) launchOptions.channel = channel;
  browser = await chromium.launch(launchOptions);
  context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    locale: 'zh-CN',
    reducedMotion: 'reduce',
  });
  page = await context.newPage();

  page.on('console', message => {
    if (message.type() !== 'error') return;
    const text = message.text();
    if (/ERR_ABORTED/i.test(text)) return;
    if ((offlineActive || Date.now() < offlineIgnoreUntil) && /ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|Failed to load resource|WebSocket connection|EventSource|Failed to fetch/i.test(text)) return;
    recordProblem('console.error', text);
  });
  page.on('pageerror', error => {
    recordProblem('pageerror', error.stack || error.message || error);
  });
  page.on('response', response => {
    const status = response.status();
    if (status < 400) return;
    if (offlineActive) return;
    recordProblem('http-response', `HTTP ${status}`, response.url());
  });
  page.on('requestfailed', request => {
    const failure = request.failure()?.errorText || 'request failed';
    if (/ERR_ABORTED/i.test(failure)) return;
    if (offlineActive || ((Date.now() < offlineIgnoreUntil) && /ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED/.test(failure))) return;
    recordProblem('requestfailed', failure, request.url());
  });

  await runStep('workspace', 'first-start canvas', '01-workspace.png', stepFirstStartCanvas);
  await runStep('upload-zh-path', 'Chinese/space PDF and Markdown import with hard-refresh readback', '02-upload-zh-path.png', stepImportChineseMaterials);
  await runStep('original-preview', 'original and citation preview', '03-original-preview.png', stepOriginalAndCitationPreview);
  await runStep('task-date', 'invalid task date blocked and valid date persisted', '04-task-date.png', stepTaskDateValidationAndReadback);
  await runStep('offline-recovery', 'missing-model draft preservation and offline/online recovery', '05-offline-recovery.png', stepOfflineDraftRecovery);

  if (summary.errors.length) {
    throw new Error(`${summary.errors.length} browser console/page/HTTP error(s) were observed`);
  }
  summary.ok = true;
}

let exitCode = 0;
try {
  await main();
} catch (error) {
  exitCode = 1;
  summary.ok = false;
  summary.failure = {
    step: currentStep,
    message: scrubText(error.stack || error.message || error),
    at: new Date().toISOString(),
  };
} finally {
  try {
    await writeSummary();
  } catch (error) {
    console.error(`Unable to write e2e-summary.json: ${error.message}`);
    exitCode = 1;
  }
  try {
    if (context) await context.close();
    if (browser) await browser.close();
  } catch (error) {
    console.error(`Unable to close the browser cleanly: ${error.message}`);
    exitCode = 1;
  }
  await writeSummary().catch(() => { });
}

if (exitCode === 0) {
  console.log('Packaged browser E2E smoke passed.');
} else {
  const failure = summary.failure?.message || 'unknown failure';
  console.error(`Packaged browser E2E smoke failed at ${summary.failure?.step || currentStep}: ${scrubText(failure)}`);
  console.error(`Diagnostics written to ${summaryPath}`);
}
process.exitCode = exitCode;
