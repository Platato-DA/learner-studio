"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { captureClientBoundary } from "@/lib/client-cache";
import { settledCourseEvidence, type CourseCitation } from "@/lib/course-citations";
import { courseMaterialOriginalUrl, getMaterialPage, readPointEvidence } from "@/lib/course-materials-api";
import { randomUuid } from "@/lib/random-uuid";
import { labFailure, previewLab, runLabStep, type LabArtifact, type LabInput } from "@/lib/reasoning-labs-api";
import { flushConversationDraft } from "@/lib/studio-conversation";
import { packs, groups, type PackId } from "@/lib/reasoning-packs";
import { cases, entryCopy } from "@/features/learner-studio/launch/entry-copy";
import { labCopy, labDraft } from "@/features/learner-studio/reasoning/copy";
import { useSpaceCopy } from "@/features/learner-studio/space-copy";
import type { CourseLabInput, CourseLabRef } from "../model/start-turn";
import type { StreamEvent } from "../model/protocol";
import { projectLearnerActivity, type ActivityCopy, type ActivityStatus } from "../trace/learner-activity";
import { ChevronDown, Square } from "lucide-react";
import { Tooltip } from "@/shared/ui/Tooltip";
import type { ActivityRailViewModel, ActivitySourceTag } from "../trace/learner-activity";
import styles from "./activity.module.css";
import labStyles from "@/features/learner-studio/reasoning/workbench.module.css";

const SplitLearnerWorkbench = dynamic(() => import("@/features/learner-studio/reasoning/SplitLearnerWorkbench"), { ssr: false });
const LabStage = dynamic(() => import("@/features/learner-studio/reasoning/LocalWorkbench").then(m => m.LabStage), { ssr: false });
const DecisionCard = dynamic(() => import("@/features/learner-studio/reasoning/DecisionCard").then(m => m.DecisionCard), { ssr: false });

export interface ActivityRailProps {
  model: ActivityRailViewModel;
  copy: { stop: string; expand: string };
  onStop?: () => void;
  onExpand?: () => void;
  onSource?: (source: ActivitySourceTag) => void;
}

function Source({ tag, onSource }: {
  tag: ActivitySourceTag;
  onSource?: ActivityRailProps["onSource"];
}) {
  const { filename, location } = tag;
  const title = [filename, location].filter(Boolean).join(" · ");
  const characters = Array.from(filename ?? "");
  const long = characters.length > 32;
  // The flexible prefix absorbs width changes. Keep the identifying tail and
  // the actual page in separate, non-ellipsized spans.
  const label = (
    <>
      {filename && (
        <bdi className={styles.filename}>
          <span>{long ? characters.slice(0, 23).join("") + "…" : characters.slice(0, -7).join("")}</span>
          <span>{characters.slice(-7).join("")}</span>
        </bdi>
      )}
      <span>{location}</span>
    </>
  );
  return onSource ? (
    <Tooltip label={title} className={styles.sourceWrap} side="top">
      <button type="button" className={styles.source} aria-label={title} onClick={() => onSource(tag)}>
        {label}
      </button>
    </Tooltip>
  ) : (
    <span className={styles.source} title={title}>{label}</span>
  );
}

export function ActivityRail({ model, copy, onStop, onExpand, onSource }: ActivityRailProps) {
  const { status, label, detail, sourceTag, canStop, isStopping, canExpand } = model;
  return (
    <div className={styles.rail} data-status={status}>
      <div className={styles.row}>
        <span role="status" aria-live="polite" aria-atomic="true"
          className={isStopping ? "sr-only" : styles.status}>
          {label}
        </span>
        {detail && <span className={styles.detail}>{detail}</span>}
        {sourceTag && <Source tag={sourceTag} onSource={onSource} />}
        <span className={styles.space} />
        {(isStopping || (canStop && onStop)) && (
          <button type="button" className={styles.control} disabled={isStopping}
            onClick={onStop} aria-label={isStopping ? label : copy.stop}>
            <Square size={10} fill="currentColor" aria-hidden="true" />
            {isStopping ? label : <span>{copy.stop}</span>}
          </button>
        )}
        {canExpand && onExpand && (
          <button type="button" className={styles.control} aria-label={copy.expand} onClick={onExpand}>
            <ChevronDown size={15} aria-hidden="true" />
            <span>{copy.expand}</span>
          </button>
        )}
      </div>
    </div>
  );
}

type PreparedLab = { ref: CourseLabRef; artifact: LabArtifact; runId: string; turnId: string };
export type ChatBench = { lab?: PreparedLab; source?: CourseCitation };

function activityCopy(zh: boolean): ActivityCopy {
  const t = labCopy[zh ? "zh" : "en"];
  const failed = zh ? "未完成" : "Failed";
  return {
    status: zh ? {
      submitting: "提交中", running: "正在处理", stopping: "正在停止…", cancelled: "已停止",
      completed: "已完成", failed, unconfirmed: "停止结果待核实，请重新打开对话",
    } : {
      submitting: "Submitting", running: "Working", stopping: "Stopping…", cancelled: "Stopped",
      completed: "Completed", failed, unconfirmed: "Stop unconfirmed. Reopen this chat to check.",
    },
    step: {
      source_verified: t.verified, witness_checked: t.checked, no_witness: t.no_witness,
      needs_binding: t.needs_binding, await_prediction: t.ready, failed,
    },
    local: {
      preparing: t.preparing, revealing: t.checking, await_prediction: t.ready,
      await_acceptance: t.checked, no_witness: t.no_witness, needs_binding: t.needs_binding,
      source_only: t.source_only, failed, aborted: t.back,
    },
    tool: zh ? "正在使用工具" : "Using a tool", checking: zh ? "正在核对资料" : "Checking sources",
    toolFinished: zh ? "工具已返回" : "Tool finished", toolFailed: zh ? "工具未完成" : "Tool failed",
    responding: zh ? "正在回答" : "Responding",
    checked: n => zh ? `已核对 ${n} 种条件` : `Conditions checked · ${n}`,
    location: (page, kind) => t[kind].replace("{n}", String(page)),
  };
}

export function ChatActivity({ scope, events, turnId, runtime, course, compact, selection, unavailable, select, onLab, onSource, onStop, onExpand }: {
  scope: { principalEpoch: number; sessionId: string | null; workspaceId: string; branchKey: string };
  events: StreamEvent[];
  turnId: string | null;
  runtime: ActivityStatus;
  course?: string;
  compact?: boolean;
  selection?: CourseLabInput;
  unavailable?: boolean;
  select: (input?: CourseLabInput) => void;
  onLab?: (lab: PreparedLab) => void;
  onSource: (source: CourseCitation) => void;
  onStop: () => void;
  onExpand: () => void;
}) {
  const { language, copy } = useSpaceCopy();
  const labels = entryCopy[language];
  const locale = language === "zh" ? "zh-CN" : "en";
  const [choosing, setChoosing] = useState(false);
  const [failure, setFailure] = useState<{ turn: string; text: string }>();
  const [attempt, setAttempt] = useState(0);
  const model = projectLearnerActivity({
    ...scope, activeTurnId: turnId, runtime, stream: { ...scope, events }, copy: activityCopy(language === "zh"),
  });
  const ref = model.activeLabRef;
  const source = model.sourceTag?.pointId && settledCourseEvidence(events)?.citations.find(row => row.pointId === model.sourceTag?.pointId);

  useEffect(() => {
    if (!ref || !turnId || !onLab) return;
    const boundary = captureClientBoundary();
    const controller = new AbortController();
    const runId = randomUuid();
    async function prepare(input: CourseLabRef, id: string, open: NonNullable<typeof onLab>) {
      await Promise.resolve();
      if (controller.signal.aborted) return;
      const artifact = await previewLab({
        ...input, run_id: runId, request_id: randomUuid(), rev: 1, op: "prepare", locale,
      }, controller.signal);
      if (controller.signal.aborted || !boundary.isCurrent()) return;
      await flushConversationDraft();
      if (!controller.signal.aborted && boundary.isCurrent()) open({ ref: input, artifact, runId, turnId: id });
    }
    void prepare(ref, turnId, onLab).catch(error => {
      if (!controller.signal.aborted && boundary.isCurrent()) setFailure({ turn: turnId, text: labCopy[language][labFailure(error)] });
    });
    return () => controller.abort();
  }, [ref, turnId, locale, language, onLab, attempt]);

  return <div className="mx-auto w-full max-w-[960px] shrink-0 px-3 text-sm">
    {model.status !== "idle" && <ActivityRail model={model} onStop={onStop} onExpand={onExpand}
      onSource={source ? () => onSource(source) : undefined}
      copy={{ stop: copy("停止", "Stop"), expand: copy("展开活动", "Expand activity") }} />}
    {failure && failure.turn === turnId && <p role="alert">{failure.text} <button type="button" className="underline" onClick={() => { setFailure(undefined); setAttempt(n => n + 1); }}>{labCopy[language].retry}</button></p>}
    {course && <div className="flex flex-wrap items-center gap-2 text-xs">
      {selection ? <>
        <span>{course} · {labels[selection.origin.id]} · {unavailable
          ? copy("课内实验暂不可用，草稿已保留。请重试或移除实验。", "Course experiments are unavailable. Your draft is kept. Retry or remove the selection.")
          : copy("点击发送，将本题和问题交给所选模型", "Click Send to share this case and question with the selected model")}</span>
        <button className="min-h-9 underline" type="button" onClick={() => select()}>{copy("移除实验", "Remove selection")}</button>
      </> : <>
        {compact ? <button type="button" className="min-h-7 underline-offset-2 hover:underline" aria-expanded={choosing} onClick={() => setChoosing(!choosing)}>
          {copy("让助手检验", "Check with the assistant")}
        </button> : <span className="text-[var(--muted-foreground)]">{copy("让助手检验", "Check with the assistant")}</span>}
        {(!compact || choosing) && cases.map(id => <button type="button" className="min-h-9 rounded-lg border border-[var(--border)] px-2"
          key={id} onClick={() => {
            setChoosing(false);
            select({ origin: { kind: "pack", id, rev: 1 }, change: packs[id].changes[0], rule: null, locale });
          }}>{labels[id]}</button>)}
        {(!compact || choosing) && <select className="min-h-9 max-w-full rounded-lg border bg-[var(--background)] px-2" aria-label={labels.explore}
          value="" onChange={event => {
            const id = event.target.value as PackId;
            if (!Object.hasOwn(packs, id)) return;
            setChoosing(false);
            select({ origin: { kind: "pack", id, rev: 1 }, change: packs[id].changes[0], rule: null, locale });
          }}>
          <option value="" disabled>{labels.explore}</option>
          {Object.entries(groups).map(([subject, names]) => <optgroup label={labels[subject as keyof typeof groups]} key={subject}>
            {names.map(id => <option key={id} value={id}>{labels[id]}</option>)}
          </optgroup>)}
        </select>}
      </>}
    </div>}
  </div>;
}

function SourcePage({ course, source, workspace }: { course: string; source: CourseCitation; workspace: string }) {
  const { language } = useSpaceCopy();
  const t = labCopy[language];
  const [page, setPage] = useState<{ text: string; filename: string; material: string; version: string; number: number }>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    const boundary = captureClientBoundary();
    async function read() {
      const proof = source.pointId ? await readPointEvidence(course, source.pointId, { version: source.version || undefined }) : null;
      if (!active || !boundary.isCurrent()) return;
      if (proof && (proof.stale || proof.reason !== "ok" ||
          (source.materialId && proof.material_id !== source.materialId) ||
          (source.version && proof.version !== source.version) ||
          (source.page && proof.page !== source.page))) throw new Error("Source changed");
      const material = proof?.material_id || source.materialId;
      const number = proof?.page || source.page;
      const version = proof?.version || source.version;
      if (!material || !number || !version) throw new Error("Incomplete source");
      const receipt = await getMaterialPage(course, material, number);
      if (receipt.version !== version || receipt.page.number !== number) throw new Error("Source changed");
      if (active && boundary.isCurrent()) setPage({
        text: receipt.page.text, filename: proof?.filename || source.filename || source.title, version, number, material,
      });
    }
    void read().catch(() => { if (active && boundary.isCurrent()) setFailed(true); });
    return () => { active = false; };
  }, [course, source]);
  if (failed) return <p role="alert" className="p-5">{t.conflict}</p>;
  if (!page) return <p role="status" className="p-5">{t.reading}</p>;
  return <article className="space-y-4 p-6">
    <a className="underline" href={courseMaterialOriginalUrl(course, page.material, page.version, workspace, page.number)}>
      {page.filename} · {t[source.pageKind].replace("{n}", String(page.number))}
    </a>
    <p className="whitespace-pre-wrap leading-8">{page.text || t.source_only}</p>
  </article>;
}

function LabPanel({ lab, ask }: { lab: PreparedLab; ask: (text: string) => void }) {
  const { language } = useSpaceCopy();
  const t = labCopy[language];
  const [artifact, setArtifact] = useState(lab.artifact);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const revision = useRef(1);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => () => request.current?.abort(), []);
  async function update(change: LabInput["change"], rule: LabInput["rule"], binding?: string, rerun = false) {
    if (request.current) return;
    const boundary = captureClientBoundary();
    const ctrl = new AbortController();
    request.current = ctrl;
    setBusy(true);
    setError("");
    try {
      const next = await runLabStep({
        input: { origin: lab.ref.origin, change, rule }, binding, rerun,
      }, lab.runId, language, () => ++revision.current, ctrl.signal,
      () => !ctrl.signal.aborted && boundary.isCurrent());
      if (ctrl.signal.aborted || !boundary.isCurrent()) return;
      setArtifact(next);
      if (!binding) setAnswer("");
    } catch (reason) {
      if (!ctrl.signal.aborted && boundary.isCurrent()) setError(t[labFailure(reason)]);
    } finally {
      if (!ctrl.signal.aborted) { request.current = null; setBusy(false); }
    }
  }
  function followUp() {
    ask(labDraft(artifact, t, entryCopy[language][lab.ref.origin.id], answer));
  }
  return <div ref={panel} tabIndex={-1} aria-busy={busy}>
    <div inert={busy}>
      <LabStage artifact={artifact} answer={answer} onChange={change => void update(change, artifact.rule_ref)} />
      <div className={labStyles.embeddedControls}>
        <DecisionCard artifact={artifact} copy={t} answer={answer} setAnswer={setAnswer}
          pendingFocus={panel}
          reveal={() => void update(artifact.change, artifact.rule_ref, artifact.binding_ref)}
          revise={rule => void update(artifact.change, rule, undefined, true)} />
        <div className={labStyles.actions}><button type="button" onClick={followUp}>{t.ask}</button></div>
      </div>
    </div>
    {busy && <p role="status" className="px-5">{t.checking}</p>}
    {error && <p role="alert" className="px-5">{error}</p>}
  </div>;
}

export function ChatWorkbench({ bench, course, workspace, right, ask, close, restore }: {
  bench: ChatBench; course: string; workspace: string; right: ReactNode;
  ask: (text: string) => void; close: () => void; restore: () => void;
}) {
  const { language } = useSpaceCopy();
  const { lab, source } = bench;
  const title = lab ? entryCopy[language][lab.ref.origin.id] : labCopy[language].source;
  return <SplitLearnerWorkbench containerMode="embedded" onClose={close}
    header={<>{source && lab && <button type="button" onClick={restore}>{title}</button>}
      <h1>{source ? source.filename || source.title : title}</h1></>}
    stage={<>
      {lab && <div hidden={!!source} className={source ? "!hidden" : ""}><LabPanel lab={lab} key={lab.runId} ask={ask} /></div>}
      {source && <SourcePage key={JSON.stringify(source)} source={source} course={course} workspace={workspace} />}
    </>}
    status={<span>{labCopy[language].decisions}</span>}
    right={<div className={styles.chat}>{right}</div>} />;
}
