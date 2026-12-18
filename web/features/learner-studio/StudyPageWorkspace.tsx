"use client";

import { studioReturnPath } from "@/lib/studio-conversation";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { ArrowLeft, ArrowUpRight, BookOpen, Bookmark, CalendarPlus, RotateCcw, Sparkles, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import MarkdownRenderer from "@/components/common/MarkdownRenderer";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { courseMaterialOriginalUrl } from "@/lib/course-materials-api";
import { RECOVERY_PRINCIPAL_CHANGED, recoveryPrincipalEpoch } from "@/lib/recovery-principal";
import {
  answerStudyPageQuestion, cancelStudyPageSection, createStudyPage, generateStudyPageSection, getStudyPage,
  saveStudyPage, StudyPageError, studySections,
  type StudyPage, type StudyPageAnswer, type StudyPageBlockErrorDetail, type StudyPageQuestion, type StudyPageSource, type StudySection,
} from "@/lib/studio-study-api";
import { scopedUrl } from "@/lib/workspace-scope";
import { StudioCard, StudioEvidenceBadge, StudioHero, StudioSectionHeading } from "./StudioUI";
import { ModelGuidance } from "@/components/access/LlmGuidanceBar";
import { OnDemandModelConnection } from "./OnDemandModelConnection";
import { getModelSetup, modelSetupV1Enabled } from "@/lib/studio-setup-api";
import { StudyDoubtStatus } from "./StudyDoubtStatus";

type Params = Pick<URLSearchParams, "get">;
type Copy = (zh: string, en: string) => string;

function subscribeToPrincipal(listener: () => void) {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
}

const primary = "inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-[var(--studio-active)] px-4 text-sm font-semibold text-[var(--studio-active-ink)] focus-visible:outline-2 focus-visible:outline-offset-4 disabled:opacity-50";
const secondary = "inline-flex min-h-10 items-center justify-center gap-2 rounded-full border border-[var(--studio-border)] px-3 text-sm font-medium hover:bg-[var(--studio-accent-wash)] focus-visible:outline-2 focus-visible:outline-offset-4 disabled:opacity-50";

export function studyPageSource(params: Params): StudyPageSource {
  const doubt = params.get("doubt");
  if (doubt) return { kind: "doubt", doubt_id: doubt };
  const task = params.get("task");
  if (task) return { kind: "plan", task_id: task };
  const point = params.get("point");
  const material = params.get("material") || undefined;
  const version = params.get("version") || undefined;
  if (point) return { kind: "point", point_id: point, material_id: material, version };
  const page = Number(params.get("page"));
  if (material && Number.isSafeInteger(page) && page > 0) return { kind: "page", material_id: material, page, version };
  return { kind: "course" };
}

/** Parallel card requests can finish in either order; only keep authoritative newer state. */
export function latestStudyPage(current: StudyPage | null, incoming: StudyPage): StudyPage {
  return current?.id === incoming.id && current.revision > incoming.revision ? current : incoming;
}

function blockError(code: string | null | undefined, copy: Copy, canRetry = true) {
  switch (code) {
    case "study_block_model_unconfigured":
      return copy("还没有可用模型。请先接入或更换模型，再重试这块内容。", "No usable model is connected. Connect or change a model, then retry this section.");
    case "study_block_model_forbidden":
      return copy("当前设置不允许调用模型。这是账号权限限制，不是缺少密钥；请联系管理员检查模型权限后重试。", "Your current settings do not allow model requests. This is an account permission limit, not a missing key; ask an administrator to check model access, then retry.");
    case "study_block_model_failed":
      return copy("模型这次没有成功回应。可以重试；持续失败时请检查或更换模型。", "The model did not respond successfully this time. Retry, or check/change the model if it keeps happening.");
    case "study_block_interrupted":
      return copy("这块内容在生成时被中断。可以安全重试，已完成的其他块不受影响。", "This section was interrupted while generating. You can safely retry it; finished sections are unaffected.");
    case "study_block_cancelled":
      return copy("已取消这块内容的生成。可以稍后重试。", "Generation of this section was cancelled. You can retry it later.");
    case "study_block_timeout":
      return copy("模型回应超时。可以单独重试这一块。", "The model took too long. You can retry this section on its own.");
    case "study_block_source_required":
      return copy("请返回学习空间，选择能够读取的资料。", "Return to the study space and choose a readable source.");
    case "study_page_source_not_found":
      return copy("原学习资料已经不存在。请返回学习空间重新选择资料。", "The original learning source no longer exists. Return to the study space and choose it again.");
    case "study_page_sources_forbidden":
      return copy("当前设置不允许读取原文资料。请返回学习空间选择可访问的原文。", "Your current settings do not allow reading source materials. Return to the study space and choose an accessible source.");
    case "study_page_source_stale":
    case "study_block_source_stale":
      return copy("原文版本已经变化。请返回学习空间重新选择当前原文。", "The original source version changed. Return to the study space and choose the current original again.");
    case "study_block_invalid_response":
      return copy("模型返回的格式不符合要求，未展示内容。可以重试，或更换模型。", "The response format was invalid. Nothing was shown. Retry or change the model.");
    case "study_block_unverified":
      return canRetry
        ? copy("这块内容未能通过原文核验。为避免误导，未核验的内容没有展示。可以查看出处后重试。", "This section did not pass source verification. Unverified content was withheld to avoid misleading you. Check the source, then retry.")
        : copy("这块内容未能通过原文核验，当前出处也不能安全重试。请返回学习空间重新选择原文。", "This section did not pass source verification, and its current source cannot be safely retried. Return to the study space and choose the original again.");
    case "study_block_incomplete":
      return copy("生成内容缺少必要部分，所以没有完整展示。重试通常可以修复。", "The generated content missed a required part, so it was not fully shown. Retrying usually fixes this.");
    case "study_block_unsafe_questions":
      return copy("生成的题目可能泄露答案、重复或带有内部标记，已被拦截。可以重试生成。", "A generated question may expose its answer, repeat another question, or contain internal markup, so it was blocked. You can regenerate it.");
    default:
      return copy("本块生成失败，其他内容可继续使用。", "This section failed. The others are still available.");
  }
}

function fieldClue(field: string, copy: Copy): string {
  const item = /^items\.(\d+)\.(prompt|expected|point_id)(?::|$)/.exec(field);
  if (item) {
    const label = item[2] === "prompt" ? copy("题干", "prompt") : item[2] === "expected" ? copy("参考答案", "expected answer") : copy("出处编号", "source reference");
    return copy(`第 ${Number(item[1]) + 1} 题${label}（${field}）`, `Question ${Number(item[1]) + 1} ${label} (${field})`);
  }
  if (field.startsWith("items")) return copy(`题目列表（${field}）`, `Question list (${field})`);
  return field;
}

function reasonClue(reason: string, copy: Copy): string {
  const labels: Record<string, string> = {
    uncited_claim: copy("缺少原文引用", "missing a source citation"),
    numeric_mismatch: copy("数字与原文不一致", "a number differs from the source"),
    unknown_point: copy("出处编号不存在", "unknown source reference"),
    stale_point: copy("原文版本已变化", "source version changed"),
    unreadable_citation: copy("引用目前不可读", "citation is unreadable"),
    answer_not_in_cited_passage: copy("答案不在引用原文中", "answer is not in the cited passage"),
    fabricated_citation: copy("出处是伪造的", "fabricated citation"),
    duplicate_prompt: copy("题目重复", "duplicate question"),
    expected_answer_visible: copy("题干泄露答案", "prompt exposes the answer"),
    citation_marker_in_question: copy("题目带有内部引用标记", "question contains internal citation markup"),
    too_many_questions: copy("题目数量超出限制", "too many questions"),
  };
  const label = labels[reason];
  return label ? `${label}（${reason}）` : reason;
}

function errorClues(detail: StudyPageBlockErrorDetail | null | undefined, copy: Copy): string[] {
  if (!detail) return [];
  const clues: string[] = [];
  if (detail.repair_attempted) clues.push(copy("已自动要求模型修正一次", "One automatic repair was requested"));
  if (Array.isArray(detail.fields) && detail.fields.length) {
    const fields = detail.fields.slice(0, 3).map(field => fieldClue(field, copy));
    clues.push(copy(`字段线索：${fields.join("、")}`, `Field clues: ${fields.join(", ")}`));
  }
  if (Array.isArray(detail.paragraphs) && detail.paragraphs.length) {
    const text = detail.paragraphs.slice(0, 3).map(row => copy(`第 ${row.index ?? "?"} 段 ${reasonClue(row.reason || "", copy)}`.trim(), `Paragraph ${row.index ?? "?"} ${reasonClue(row.reason || "", copy)}`.trim())).join(copy("；", "; "));
    clues.push(copy(`段落线索：${text}`, `Paragraph clues: ${text}`));
  }
  if (Array.isArray(detail.reasons) && detail.reasons.length) {
    const reasons = detail.reasons.slice(0, 3).map(reason => reasonClue(reason, copy));
    clues.push(copy(`核验原因：${reasons.join("、")}`, `Verification reasons: ${reasons.join(", ")}`));
  }
  return clues.slice(0, 3);
}

function modelActionFor(code: string | null | undefined): boolean {
  // Forbidden is an account permission limit, not a missing or broken model:
  // never offer "Check or change model" for it.
  return code === "study_block_model_unconfigured" ||
    code === "study_block_model_failed" || code === "study_block_invalid_response";
}

function sourceActionFor(code: string | null | undefined): boolean {
  return code === "study_block_source_required" || code === "study_page_source_not_found" ||
    code === "study_page_sources_forbidden" || code === "study_page_source_stale" || code === "study_block_source_stale";
}

function retryableBlock(block: StudyPage["blocks"][StudySection], failed: boolean): boolean {
  if (block.status === "pending") return true;
  if (!failed) return false;
  return block.error_detail?.retryable !== false && !sourceActionFor(block.error);
}

function sourceLocation(kind: string, number: number, copy: Copy) {
  if (kind === "slide") return copy(`第 ${number} 张`, `Slide ${number}`);
  if (kind === "block") return copy(`第 ${number} 段`, `Block ${number}`);
  return copy(`第 ${number} 页`, `Page ${number}`);
}

function StudyQuestion({ question, section, pageId, courseId, workspace, copy }: {
  question: StudyPageQuestion; section: "self_test" | "recall"; pageId: string; courseId: string; workspace: string; copy: Copy;
}) {
  const answerId = useId();
  const [value, setValue] = useState("");
  const [submitted, setResult] = useState<StudyPageAnswer | null>(null);
  const result = submitted ?? question.answer;
  const [working, setWorking] = useState(false);
  const [error, setError] = useState(false);

  async function submit(answer: string) {
    if (working || (section === "self_test" && !answer.trim())) return;
    const epoch = recoveryPrincipalEpoch();
    setWorking(true);
    setError(false);
    try {
      const evaluated = await answerStudyPageQuestion(pageId, section, question.id, answer.trim(), workspace);
      if (epoch === recoveryPrincipalEpoch()) setResult(evaluated);
    } catch {
      if (epoch === recoveryPrincipalEpoch()) setError(true);
    } finally {
      setWorking(false);
    }
  }

  const resultKind = result?.result ?? (result?.correct === true ? "correct" : result?.correct === false ? "wrong" : null);
  const maxAttempts = result?.max_attempts ?? 3;
  const attemptCount = result?.attempt_count ?? (result ? 1 : 0);
  const remaining = result?.attempts_remaining ?? Math.max(0, maxAttempts - attemptCount);
  const retryable = (resultKind === "partial" || resultKind === "wrong") && (result?.can_retry ?? remaining > 0);
  const limitReached = (resultKind === "partial" || resultKind === "wrong") && !retryable && attemptCount >= maxAttempts;
  const showForm = !result || retryable;
  const status = resultKind === "correct" ? copy("正确", "Correct")
    : resultKind === "partial" ? copy("部分正确", "Partially correct")
    : resultKind === "wrong" ? copy("回答有误", "Answer needs work")
    : copy("参考答案", "Reference answer");
  const statusTone = resultKind === "correct" ? "text-[var(--success)]"
    : resultKind === "partial" ? "text-amber-700 dark:text-amber-300"
    : resultKind === "wrong" ? "text-[var(--destructive)]"
    : "text-[var(--studio-muted)]";
  const attemptHint = !result ? copy(`最多可提交 ${maxAttempts} 次`, `Up to ${maxAttempts} submissions`)
    : remaining > 0 && (resultKind === "partial" || resultKind === "wrong") ? copy(`还可再试 ${remaining} 次（共 ${maxAttempts} 次）`, `${remaining} of ${maxAttempts} attempts left`)
    : limitReached ? copy(`已达 ${maxAttempts} 次提交上限`, `Submission limit reached (${maxAttempts})`)
    : "";

  return <li className="min-w-0 rounded-xl border border-[var(--studio-border)] p-4">
    <MarkdownRenderer content={question.prompt} allowHtml={false} enableImages={false} enableMermaid={false} />
    {result && <div className="mt-3 space-y-2 rounded-lg bg-[var(--studio-canvas)] p-3" role="status">
      <p className={`text-sm font-semibold ${statusTone}`}>{status}</p>
      <MarkdownRenderer content={result.expected} allowHtml={false} enableImages={false} enableMermaid={false} />
      {result.feedback && <p className="text-sm text-[var(--studio-muted)]">{result.feedback}</p>}
      {attemptHint && <p className="text-xs font-medium text-[var(--studio-muted)]">{attemptHint}</p>}
      {result.citation && <a className="text-sm font-medium underline underline-offset-4" target="_blank" rel="noreferrer"
        href={courseMaterialOriginalUrl(courseId, result.citation.material_id, result.citation.version, workspace, result.citation.page)}>
        {copy(`核对原文 · ${result.citation.filename}`, `Check original · ${result.citation.filename}`)}
      </a>}
    </div>}
    {showForm ? <form className="mt-3 space-y-2" onSubmit={(event: FormEvent) => { event.preventDefault(); void submit(value); }}>
      <label htmlFor={answerId} className="sr-only">{copy("你的答案", "Your answer")}</label>
      <textarea id={answerId} value={value} rows={2} maxLength={1000} onChange={event => setValue(event.target.value)}
        placeholder={copy("先试着回答", "Try an answer first")} className="w-full resize-y rounded-lg border border-[var(--studio-border)] bg-[var(--studio-surface)] px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-[var(--studio-accent)]" />
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" className={secondary} disabled={working || !value.trim()}>{retryable ? copy("再试一次", "Try again") : copy("提交答案", "Submit answer")}</button>
        {section === "recall" && <button type="button" className={secondary} disabled={working} onClick={() => void submit("")}>{copy("翻看记忆卡", "Reveal card")}</button>}
        {!result && <span className="text-xs text-[var(--studio-muted)]">{attemptHint}</span>}
      </div>
      {error && <p role="alert" className="text-sm text-[var(--destructive)]">{copy("未能提交，答案仍在这里。", "Submission failed. Your answer is still here.")}</p>}
    </form> : null}
  </li>;
}

function StudyPageContent({ workspace, courseId, pageId, source, copy, zh, returnTo }: {
  workspace: string; courseId: string; pageId: string; source: StudyPageSource; copy: Copy; zh: boolean; returnTo?: string;
}) {
  const router = useRouter();
  const [loadedLesson, setLesson] = useState<StudyPage | null>(null);
  const [readError, setReadError] = useState<"stale" | "unavailable" | null>(null);
  const [readAttempt, setReadAttempt] = useState(0);
  const [creating, setCreating] = useState(false);
  const starting = useRef(false);
  const [connectOpen, setConnectOpen] = useState(false);
  const [connectionNotice, setConnectionNotice] = useState<"connected" | "error" | null>(null);
  const setupEnabled = modelSetupV1Enabled();
  const [inFlight, setInFlight] = useState<StudySection[]>([]);
  const [queuedSections, setQueuedSections] = useState<StudySection[]>([]);
  const [cancelledSections, setCancelledSections] = useState<StudySection[]>([]);
  const [failedRequests, setFailedRequests] = useState<StudySection[]>([]);
  const [action, setAction] = useState<"note" | "plan" | null>(null);
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState(false);
  const current = useRef(true);
  const requestedPageId = useRef(pageId);
  requestedPageId.current = pageId;
  const requestId = useRef("");
  const locks = useRef(new Set<StudySection>());
  const generationQueue = useRef<{ pageId: string; section: StudySection; expectedAttempt: number }[]>([]);
  const generationPumpRunning = useRef(false);
  const cancelledGeneration = useRef(new Set<StudySection>());
  const lesson = !pageId || loadedLesson?.id === pageId ? loadedLesson : null;

  const update = (value: StudyPage) => {
    if (!requestedPageId.current || requestedPageId.current === value.id) {
      setLesson(previous => latestStudyPage(previous, value));
    }
  };
  useEffect(() => {
    current.current = true;
    return () => { current.current = false; };
  }, []);

  useEffect(() => {
    if (!pageId) return;
    let active = true;
    getStudyPage(pageId, workspace).then(value => {
      if (active) {
        setLesson(previous => latestStudyPage(previous, value));
        setReadError(null);
      }
    }).catch(error => { if (active) setReadError(error instanceof StudyPageError && error.status === 409 ? "stale" : "unavailable"); });
    return () => { active = false; };
  }, [pageId, readAttempt, workspace]);

  const lessonId = lesson?.id;
  const running = lesson && studySections.some(section => lesson.blocks[section].status === "running");
  useEffect(() => {
    if (!lessonId || !running) return;
    let active = true;
    const timer = window.setInterval(() => void getStudyPage(lessonId, workspace).then(value => {
      if (active) setLesson(previous => latestStudyPage(previous, value));
    }).catch(() => {}), 1500);
    return () => { active = false; window.clearInterval(timer); };
  }, [lessonId, running, workspace]);

  function syncQueuedSections() {
    setQueuedSections(generationQueue.current.map(request => request.section));
  }

  async function runGeneration(request: { pageId: string; section: StudySection; expectedAttempt: number }) {
    const { pageId: id, section, expectedAttempt } = request;
    if (locks.current.has(section) || cancelledGeneration.current.has(section)) return;
    locks.current.add(section);
    setInFlight(sections => sections.includes(section) ? sections : [...sections, section]);
    setFailedRequests(sections => sections.filter(item => item !== section));
    const epoch = recoveryPrincipalEpoch();
    const stillHere = () => current.current && epoch === recoveryPrincipalEpoch();
    try {
      const updated = await generateStudyPageSection(id, section, expectedAttempt, workspace);
      if (stillHere() && !cancelledGeneration.current.has(section)) update(updated);
    } catch (error) {
      if (!stillHere()) return;
      if (error instanceof StudyPageError && error.status === 409) {
        try {
          const reported = await getStudyPage(id, workspace);
          if (stillHere()) update(reported);
        } catch {
          if (stillHere()) setFailedRequests(sections => [...sections, section]);
        }
      } else if (!cancelledGeneration.current.has(section)) {
        setFailedRequests(sections => [...sections, section]);
      }
    } finally {
      locks.current.delete(section);
      if (stillHere()) setInFlight(sections => sections.filter(item => item !== section));
    }
  }

  async function pumpGenerationQueue() {
    if (generationPumpRunning.current) return;
    generationPumpRunning.current = true;
    try {
      while (generationQueue.current.length > 0) {
        const request = generationQueue.current.shift();
        if (!request) break;
        syncQueuedSections();
        if (!cancelledGeneration.current.has(request.section)) await runGeneration(request);
      }
    } finally {
      generationPumpRunning.current = false;
    }
  }

  function generate(value: StudyPage, section: StudySection) {
    if (locks.current.has(section) || generationQueue.current.some(request => request.section === section)) return;
    cancelledGeneration.current.delete(section);
    setCancelledSections(sections => sections.filter(item => item !== section));
    generationQueue.current.push({
      pageId: value.id,
      section,
      expectedAttempt: value.blocks[section].attempt,
    });
    syncQueuedSections();
    void pumpGenerationQueue();
  }

  async function cancelGeneration(value: StudyPage, section: StudySection) {
    cancelledGeneration.current.add(section);
    setCancelledSections(sections => sections.includes(section) ? sections : [...sections, section]);
    const queuedIndex = generationQueue.current.findIndex(request => request.section === section);
    if (queuedIndex >= 0) {
      generationQueue.current.splice(queuedIndex, 1);
      syncQueuedSections();
      return;
    }
    if (!locks.current.has(section) && value.blocks[section].status !== "running") return;
    // The cancel endpoint revokes the write claim. Keep the generation request
    // open until its provider call drains so the queue cannot overlap calls.
    try {
      const updated = await cancelStudyPageSection(value.id, section, null, workspace);
      if (current.current) update(updated);
    } catch {
      // The local cancelled state is still honest: the late response is ignored
      // and the next manual retry reclaims the block with its current attempt.
    }
  }

  async function start() {
    if (starting.current || connectOpen || !courseId) return;
    starting.current = true;
    const epoch = recoveryPrincipalEpoch();
    setCreating(true);
    setReadError(null);
    try {
      if (setupEnabled) {
        setConnectionNotice(null);
        const state = await getModelSetup().catch(() => null);
        if (!current.current || epoch !== recoveryPrincipalEpoch() || requestedPageId.current !== pageId) return;
        if (!state) {
          setConnectionNotice("error");
          return;
        }
        if (state.offline_trial || state.status === "not_configured" || state.status === "permission_denied") {
          setConnectOpen(true);
          return;
        }
      }
      requestId.current ||= crypto.randomUUID();
      const created = await createStudyPage({ course_id: courseId, source, request_id: requestId.current, language: zh ? "zh" : "en" }, workspace);
      if (!current.current || epoch !== recoveryPrincipalEpoch() || requestedPageId.current !== pageId) return;
      update(created);
      const query = new URLSearchParams({ course: courseId, lesson: created.id });
      switch (source.kind) {
        case "doubt": query.set("doubt", source.doubt_id); break;
        case "plan": query.set("task", source.task_id); break;
        case "page":
          query.set("material", source.material_id);
          query.set("page", String(source.page));
          break;
        case "point":
          query.set("point", source.point_id);
          if (source.material_id) query.set("material", source.material_id);
          break;
      }
      if ((source.kind === "point" || source.kind === "page") && source.version) query.set("version", source.version);
      if (returnTo) query.set("return", returnTo);
      router.replace(scopedUrl(`/studio/study?${query}`, workspace));
      for (const section of studySections) {
        if (created.blocks[section].status === "pending") generate(created, section);
      }
    } catch (error) {
      if (current.current && epoch === recoveryPrincipalEpoch()) setReadError(error instanceof StudyPageError && error.status === 409 ? "stale" : "unavailable");
    } finally {
      starting.current = false;
      if (current.current) setCreating(false);
    }
  }

  async function confirmSave() {
    if (!lesson || !action || saving) return;
    const epoch = recoveryPrincipalEpoch();
    setSaving(true);
    setActionError(false);
    try {
      const saved = await saveStudyPage(lesson.id, action, workspace);
      if (!current.current || epoch !== recoveryPrincipalEpoch()) return;
      update(saved);
      setAction(null);
    } catch {
      if (current.current && epoch === recoveryPrincipalEpoch()) setActionError(true);
    } finally {
      if (current.current) setSaving(false);
    }
  }

  const labels: Record<StudySection, string> = {
    explanation: copy("讲解", "Explanation"), sources: copy("原文出处", "Original sources"),
    example: copy("例题", "Worked example"), self_test: copy("自测", "Self-test"), recall: copy("记忆卡", "Recall cards"),
  };
  const doubtId = source.kind === "doubt" ? source.doubt_id : lesson?.source.kind === "doubt" ? lesson.source.doubt_id : "";
  const back = doubtId ? `/studio?doubt=${encodeURIComponent(doubtId)}#studio-doubts`
    : returnTo ?? ((lesson?.course_id || courseId) ? `/courses/${encodeURIComponent(lesson?.course_id || courseId)}` : "/courses");
  const hasAnswer = lesson && ["explanation", "example", "self_test", "recall"].some(kind => lesson.blocks[kind as StudySection].status === "ready");
  const firstCitation = lesson ? studySections.flatMap(section => lesson.blocks[section].content?.citations ?? [])[0] : undefined;
  const content = <main className="min-h-0 h-full flex-1 overflow-y-auto bg-[var(--studio-canvas)]">
    <div className="studio-page space-y-5">
      {connectOpen && <OnDemandModelConnection onClose={() => setConnectOpen(false)}
        onConnected={() => {
          setConnectOpen(false);
          setConnectionNotice("connected");
        }} />}
      {connectionNotice && <p role="status">{connectionNotice === "connected"
        ? copy("已连接。再次确认生成才会发送资料。", "Connected. Confirm generation again to send material.")
        : copy("无法读取模型设置，请重试。未发送资料。", "Cannot read model settings. Retry. No material was sent.")}</p>}
      <Link href={scopedUrl(back, workspace)} className={secondary}><ArrowLeft size={15} aria-hidden />{doubtId ? copy("返回这条疑问", "Back to this question") : copy("返回学习空间", "Back to study space")}</Link>
      <StudioHero title={lesson?.title || copy("一键学习页", "Study page")}
        description={lesson ? undefined : copy("生成讲解、原文出处、例题、自测和记忆卡。", "Create an explanation, original sources, a worked example, a self-test, and recall cards.")}
        actions={lesson ? <Link className={secondary} href={scopedUrl(`/chat/${encodeURIComponent(lesson.session_id)}`, workspace)}><BookOpen size={15} aria-hidden />{copy("关联会话", "Open conversation")}</Link> : undefined} />
      {!lesson && <StudioCard className="flex flex-wrap items-center justify-between gap-4">
        {!courseId && !pageId ? <>
          <div className="max-w-[58ch]">
            <h2 className="text-base font-semibold">{copy("先选择要学习的一页", "Choose a page to study first")}</h2>
            <p className="mt-2 text-sm leading-6 text-[var(--studio-muted)]">{copy("学习页需要知道课程、资料页面、知识点或疑问。请从课程中选择一页，再回到这里开始学习。", "A study page needs a course, material page, knowledge point, or question. Choose a page from a course, then return here to study.")}</p>
          </div>
          <Link className={primary} href={scopedUrl("/courses", workspace)}><BookOpen size={16} aria-hidden />{copy("从课程选择一页开始学习", "Choose a page from a course to study")}</Link>
        </> : <>
          <p className="max-w-[52ch] text-sm text-[var(--studio-muted)]">{pageId ? readError ? copy("暂时无法读取已保存的学习页。", "The saved study page is unavailable.") : copy("正在读取学习页。", "Loading the study page.")
            : copy("生成会将问题和相关原文片段发送给模型，最多调用模型 4 次。原文出处在本机读取。", "Generation sends the question and relevant excerpts to the model. Up to 4 model requests. Sources are read locally.")}</p>
          {courseId && !pageId && <button type="button" className={primary} disabled={creating} onClick={() => void start()}><Sparkles size={16} aria-hidden />{creating ? copy("正在准备…", "Preparing…") : copy("生成学习页", "Generate study page")}</button>}
          {pageId && readError === "unavailable" && <button type="button" className={secondary} onClick={() => { setReadError(null); setReadAttempt(attempt => attempt + 1); }}>{copy("重新读取", "Try again")}</button>}
        </>}
      </StudioCard>}
      {readError && <p role="alert" className="text-sm text-[var(--destructive)]">{readError === "stale"
        ? copy("资料版本已变更，请返回学习空间重新选择原文。", "The source version changed. Return to the study space to select the original again.")
        : copy("暂时打不开学习页。请核对该空间和材料，或重试。", "Cannot open the study page. Check the space and source, or try again.")}</p>}
      {lesson && <>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <StudioEvidenceBadge level={lesson.knowledge_basis === "grounded" ? "source" : lesson.knowledge_basis === "general" ? "generated" : "review"}>
            {lesson.knowledge_basis === "grounded" ? copy("根据当前原文", "Based on current source material")
              : lesson.knowledge_basis === "general" ? copy("通用知识 · 无原文依据", "General knowledge · No original source")
              : copy("原文不可用", "Original source unavailable")}
          </StudioEvidenceBadge>
          {hasAnswer && <div className="flex flex-wrap gap-2">
            <button type="button" disabled={Boolean(lesson.notebook_record_id)} className={secondary} onClick={() => { setAction("note"); setActionError(false); }}><Bookmark size={15} aria-hidden />{lesson.notebook_record_id ? copy("已存入笔记", "Saved to notes") : copy("存为笔记", "Save as a note")}</button>
            {lesson.blocks.self_test.status === "ready" && <button type="button" disabled={Boolean(lesson.plan_task_id)} className={secondary} onClick={() => { setAction("plan"); setActionError(false); }}><CalendarPlus size={15} aria-hidden />{lesson.plan_task_id ? copy("已加入计划", "Added to plan") : copy("自测加入计划", "Add self-test to plan")}</button>}
          </div>}
        </div>
        {lesson.source.kind === "doubt" && hasAnswer && <StudyDoubtStatus courseId={lesson.course_id} doubtId={lesson.source.doubt_id} locale={zh ? "zh" : "en"} workspace={workspace} />}
        <div className="grid gap-4 lg:grid-cols-2">
          {studySections.map(section => {
            const block = lesson.blocks[section];
            const isQueued = queuedSections.includes(section);
            const cancelled = cancelledSections.includes(section) || block.error === "study_block_cancelled";
            const isRunning = !cancelled && (inFlight.includes(section) || (!isQueued && block.status === "running"));
            const failed = !cancelled && (block.status === "failed" || failedRequests.includes(section));
            const chooseAgain = sourceActionFor(block.error) || (block.error === "study_block_unverified" && block.error_detail?.retryable === false);
            const questions = (section === "self_test" ? block.content?.questions : block.content?.cards) ?? [];
            return <StudioCard key={section} as="article" className={section === "explanation" ? "lg:col-span-2" : undefined}>
              <StudioSectionHeading title={labels[section]} actions={
                isQueued || isRunning
                  ? <button type="button" className={secondary} onClick={() => void cancelGeneration(lesson, section)}><X size={14} aria-hidden />{copy("取消", "Cancel")}</button>
                  : retryableBlock(block, failed || cancelled) && <button type="button" className={secondary} onClick={() => { setConnectionNotice(null); generate(lesson, section); }}><RotateCcw size={14} aria-hidden />{failed || cancelled ? copy("重试", "Retry") : copy("生成本块", "Generate section")}</button>
              } />
              {isQueued ? <p className="mt-3 text-sm text-[var(--studio-muted)]" role="status">{copy("排队中，等待上一块完成", "Queued; waiting for the previous section")}</p>
                : isRunning ? <p className="mt-3 text-sm text-[var(--studio-muted)]" role="status">{copy("正在生成…", "Generating…")}</p>
                : cancelled ? <div className="mt-3 space-y-2 rounded-lg border border-[var(--studio-border)] p-3" role="status">
                  <p className="text-sm text-[var(--studio-muted)]">{copy("已取消生成。未写入新的块内容，可以安全重试。", "Generation cancelled. No new section content was written; retrying is safe.")}</p>
                </div>
                : failed ? <div className="mt-3 space-y-2 rounded-lg border border-[var(--studio-border)] p-3" role="alert">
                  <p className="text-sm text-[var(--destructive)]">{blockError(block.error, copy, retryableBlock(block, failed))}</p>
                  {errorClues(block.error_detail, copy).map(clue => <p key={clue} className="text-xs text-[var(--studio-muted)]">{clue}</p>)}
                  {(modelActionFor(block.error) || chooseAgain || (block.error === "study_block_unverified" && firstCitation)) && <div className="flex flex-wrap gap-2 pt-1">
                    {setupEnabled && block.error === "study_block_model_unconfigured"
                      ? <button type="button" className={secondary} onClick={() => setConnectOpen(true)}>{copy("连接学习助手", "Connect learning assistant")}</button>
                      : modelActionFor(block.error) && <Link className={secondary} href={scopedUrl("/settings/llm", workspace)}>{copy("检查或更换模型", "Check or change model")}</Link>}
                    {chooseAgain && <Link className={secondary} href={scopedUrl(back, workspace)}>{copy("返回学习空间重新选择", "Return and choose again")}</Link>}
                    {block.error === "study_block_unverified" && firstCitation && <a className={secondary} target="_blank" rel="noreferrer"
                      href={courseMaterialOriginalUrl(lesson.course_id, firstCitation.material_id, firstCitation.version, workspace, firstCitation.page)}>{copy("查看引用出处", "Open cited source")}</a>}
                  </div>}
                </div>
                : block.status === "pending" ? <p className="mt-3 text-sm text-[var(--studio-muted)]">{copy("等待生成", "Waiting to generate")}</p>
                : <div className="mt-3 space-y-3">
                  {section !== "sources" && <StudioEvidenceBadge level="generated">{copy("AI 生成", "AI-generated")}</StudioEvidenceBadge>}
                  {block.content?.text && <MarkdownRenderer content={block.content.text} allowHtml={false} enableImages={false} enableMermaid={false} />}
                  {block.content?.citations?.length ? <ul className="space-y-3">
                    {block.content.citations.map(item => <li key={`${item.material_id}:${item.version}:${item.point_id}:${item.page}`} className="rounded-lg bg-[var(--studio-canvas)] p-3">
                      <a className="inline-flex items-center gap-1.5 break-all text-sm font-semibold text-[var(--studio-accent)] underline underline-offset-4" href={courseMaterialOriginalUrl(lesson.course_id, item.material_id, item.version, workspace, item.page)} target="_blank" rel="noreferrer">{item.filename} · {sourceLocation(item.page_kind, item.page, copy)}<ArrowUpRight size={14} aria-hidden /></a>
                      <blockquote className="mt-1 text-sm leading-6 text-[var(--studio-muted)]">{item.quote}</blockquote>
                    </li>)}
                  </ul> : null}
                  {(section === "self_test" || section === "recall") && questions.length > 0 && <ul className="space-y-3">
                    {questions.map(question => <StudyQuestion key={`${lesson.id}:${block.attempt}:${question.id}`} question={question} section={section} pageId={lesson.id} courseId={lesson.course_id} workspace={workspace} copy={copy} />)}
                  </ul>}
                </div>}
            </StudioCard>;
          })}
        </div>
      </>}
      <ConfirmDialog open={action !== null} title={action === "note" ? copy("保存学习笔记", "Save study note") : copy("加入学习计划", "Add to study plan")}
        confirmLabel={copy("确认", "Confirm")} busy={saving} onCancel={() => { setAction(null); setActionError(false); }} onConfirm={() => void confirmSave()}>
        {action === "note" ? copy("把已生成的学习内容保存到当前工作区的笔记。", "Save the finished learning content to notes in this workspace.") : copy("在当前工作区创建一个自测任务。", "Create a self-test task in this workspace.")}
        {actionError && <p role="alert" className="mt-2 text-[var(--destructive)]">{copy("未能保存。请重试。", "Saving failed. Try again.")}</p>}
      </ConfirmDialog>
    </div>
  </main>;
  if (!setupEnabled) return content;
  return <div className="flex h-full flex-col">
    {connectionNotice !== "connected" &&
      <ModelGuidance busy={creating} onConnect={() => { setConnectionNotice(null); setConnectOpen(true); }} />}
    {content}
  </div>;
}

export default function StudyPageWorkspace() {
  const query = useSearchParams();
  const { i18n } = useTranslation();
  const epoch = useSyncExternalStore(subscribeToPrincipal, recoveryPrincipalEpoch, () => 0);
  const zh = (i18n.language || "en").startsWith("zh");
  const workspace = query.get("dt_workspace") ?? query.get("workspace") ?? "";
  const courseId = query.get("course") || "";
  const source = studyPageSource(query);
  const returnTo = studioReturnPath(query.get("return"), true);
  return <StudyPageContent key={JSON.stringify([epoch, workspace, courseId, source])} workspace={workspace} courseId={courseId}
    pageId={query.get("lesson") || ""} source={source} returnTo={returnTo} copy={(chinese, english) => zh ? chinese : english} zh={zh} />;
}
