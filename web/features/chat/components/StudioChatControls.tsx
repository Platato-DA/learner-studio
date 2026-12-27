"use client";

import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import Link from "next/link";
import { ArrowLeft, Clock3, Maximize2, PanelRightClose, Wrench } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { StudyCourse } from "@/lib/courses-api";
import type { SessionSummary } from "@/lib/session-api";
import { AGENDA_SCOPE, GENERAL_SCOPE, courseScope, recentStudySessions, studioConversationHref, studySessionScope } from "@/lib/studio-conversation";
import { scopedUrl } from "@/lib/workspace-scope";
import { StudioToolDirectory } from "./StudioToolDirectory";

export function StudioChatControls({
  embedded, compact, workspace, sessionId, scope, courses, disabled, visibleModes,
  card, returnTo, autoOpenTools, modelMissing, onScope, onClose, onNavigate, onMode, onSearch,
}: {
  embedded: boolean;
  compact?: boolean;
  workspace: string;
  sessionId: string | null;
  scope: string;
  courses: StudyCourse[];
  disabled: boolean;
  visibleModes: string[];
  card?: string | null;
  returnTo?: string;
  autoOpenTools: boolean;
  modelMissing: boolean;
  onScope: (value: string) => void;
  onClose?: () => void;
  onNavigate: (path: string) => void;
  onMode: (mode: string, scope?: string) => void;
  onSearch: (tool: "web_search" | "paper_search") => void;
}) {
  const { i18n } = useTranslation();
  const chinese = i18n.language.startsWith("zh");
  const words = (zh: string, en: string) => chinese ? zh : en;
  const [history, setHistory] = useState<SessionSummary[] | null>(null);
  const [historyError, setHistoryError] = useState(false);
  const historyRef = useRef<HTMLDetailsElement>(null);
  const toolsRef = useRef<HTMLDetailsElement>(null);
  const focusTools = useCallback(() => {
    toolsRef.current?.querySelector("summary")?.focus({ preventScroll: true });
  }, []);
  const [toolsOpen, setToolsOpen] = useState(autoOpenTools);
  useEffect(() => {
    if (autoOpenTools && toolsRef.current) toolsRef.current.open = true;
  }, [autoOpenTools]);
  const loadHistory = async () => {
    setHistoryError(false);
    try {
      setHistory(await recentStudySessions(workspace, true));
    } catch {
      setHistoryError(true);
    }
  };
  const follow = (event: MouseEvent<HTMLAnchorElement>, href: string) => {
    if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    if (historyRef.current) historyRef.current.open = false;
    if (toolsRef.current) toolsRef.current.open = false;
    onNavigate(href);
  };
  const focusSummary = (details: HTMLDetailsElement) => {
    details.open = false;
    details.querySelector("summary")?.focus();
  };
  const changedLayout = !embedded && returnTo ? scopedUrl(returnTo, workspace)
    : studioConversationHref({ workspace, scope, sessionId, embedded: !embedded, card });
  const label = words("学习对话", "Study conversation");
  const menuClass = "absolute top-full z-40 mt-2 max-h-[min(66dvh,540px)] w-[min(17rem,calc(100vw-2rem))] overflow-y-auto rounded-xl border border-[var(--studio-border)] bg-[var(--studio-surface)] p-2 shadow-lg";
  const itemClass = "block w-full rounded-md px-2 py-2 text-left text-sm hover:bg-[var(--muted)]";

  return (
    <div className={`relative z-20 shrink-0 border-b border-[var(--studio-border)] bg-[var(--studio-surface)] px-3 sm:px-4 ${compact ? "flex flex-wrap items-center gap-x-4 py-1" : "py-2.5"}`}>
      <div className="flex flex-wrap items-center justify-between gap-y-1">
        <h2 className={compact ? "sr-only" : "mr-1 whitespace-nowrap text-sm font-semibold"}>{label}</h2>
        <div className="relative flex items-center gap-0.5">
          <details ref={historyRef} onToggle={event => { if (event.currentTarget.open) void loadHistory(); }}
            onKeyDown={event => { if (event.key === "Escape") focusSummary(event.currentTarget); }}>
            <summary className="studio-header-action cursor-pointer list-none gap-1" aria-label={words("对话历史", "Conversation history")}>
              <Clock3 size={14} aria-hidden /> <span className="text-xs">{words("历史", "History")}</span>
            </summary>
            <div className={`${menuClass} ${compact ? "left-0" : "right-0"}`}>
              {historyError ? <button type="button" className={itemClass} onClick={() => void loadHistory()}>{words("历史读取失败，重试", "Could not load history. Retry")}</button>
                : history === null ? <p className="px-2 py-2 text-xs">{words("读取历史…", "Loading history…")}</p>
                : !history.length ? <p className="px-2 py-2 text-xs">{words("还没有对话", "No conversations yet")}</p>
                : history.map(row => {
                    const targetScope = studySessionScope(row);
                    const target = studioConversationHref({ workspace, scope: targetScope, sessionId: row.session_id, embedded, returnTo });
                    const name = courses.find(course => courseScope(course.id) === targetScope)?.name
                      ?? (targetScope === AGENDA_SCOPE ? words("课程安排", "Study agenda") : words("通用问答", "General Q&A"));
                    return <Link key={row.session_id} className={itemClass} href={target} onClick={event => follow(event, target)} aria-current={sessionId === row.session_id ? "page" : undefined}>
                      <span className="block truncate">{row.title?.trim() && row.title !== "New Chat" ? row.title : row.last_message?.trim().slice(0, 64) || name}</span>
                      <span className="block truncate text-xs text-[var(--studio-muted)]">{name}</span>
                    </Link>;
                  })}
            </div>
          </details>
          <Link href={changedLayout} onClick={event => follow(event, changedLayout)} className="studio-header-action gap-1">
            {embedded ? <Maximize2 size={14} aria-hidden /> : <ArrowLeft size={14} aria-hidden />}
            <span className="text-xs">{embedded ? words("展开", "Expand") : returnTo ? words("返回原处", "Back to where you were") : words("回到画布", "Back to canvas")}</span>
          </Link>
          {embedded && <button className="studio-header-action" type="button" aria-label={words("收起学习对话", "Collapse study conversation")} onClick={onClose}>
            <PanelRightClose size={16} aria-hidden />
          </button>}
        </div>
      </div>
      <div className={`flex items-center gap-2 ${compact ? "min-w-0 flex-[1_1_18rem]" : "mt-1"}`}>
        <label className="flex min-w-0 flex-1 items-center gap-2 text-xs text-[var(--studio-muted)]">
          {words("学习范围", "Study scope")}
          <select value={scope} onChange={event => onScope(event.target.value)} disabled={disabled}
            className="min-h-9 min-w-0 flex-1 rounded-lg border border-[var(--studio-border)] bg-[var(--studio-bg)] px-1.5 text-sm text-[var(--studio-ink)]">
            <option value={AGENDA_SCOPE}>{words("全部课程的安排", "Plans across courses")}</option>
            {courses.filter(course => course.status !== "archived").map(course =>
              <option key={course.id} value={courseScope(course.id)}>{course.name}</option>,
            )}
            {scope.startsWith("course:") && !courses.some(course => courseScope(course.id) === scope) &&
              <option value={scope}>{words("正在读取课程", "Loading course")}</option>}
            <option value={GENERAL_SCOPE}>{words("通用问答", "General Q&A")}</option>
          </select>
        </label>
        <details ref={toolsRef} className="relative shrink-0" onToggle={event => setToolsOpen(event.currentTarget.open)}
          onKeyDown={event => { if (event.key === "Escape") focusSummary(event.currentTarget); }}>
          <summary className="studio-header-action cursor-pointer list-none gap-1">
            <Wrench size={14} aria-hidden /><span className="text-xs">{words("学习工具", "Study tools")}</span>
          </summary>
          <div className={`${menuClass} right-0`}>
            {toolsOpen && <StudioToolDirectory workspace={workspace} scope={scope} courses={courses}
              modes={visibleModes} modelMissing={modelMissing} disabled={disabled} onNavigate={follow}
              onSearchRecovered={focusTools}
              onMode={(mode, target) => { if (toolsRef.current) focusSummary(toolsRef.current); onMode(mode, target); }}
              onSearch={tool => { if (toolsRef.current) focusSummary(toolsRef.current); onSearch(tool); }} />}
          </div>
        </details>
      </div>
    </div>
  );
}
