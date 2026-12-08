"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useTranslation } from "react-i18next";
import { apiFetch, apiUrl } from "@/lib/api";
import type { StudyCourse } from "@/lib/courses-api";
import { courseScope, scopedCourseId } from "@/lib/studio-conversation";
import { fetchSettingsReadiness, readinessRowHref, USABLE_READINESS_STATES, type SettingsReadinessRow } from "@/lib/settings-readiness";
import { scopedUrl } from "@/lib/workspace-scope";
import { toolAvailabilityCopy } from "@/lib/tool-availability";

type SearchTool = "web_search" | "paper_search";
type ToolStatus = { name: string; enabled: boolean; available: boolean; coming_soon: boolean; unavailable_reason?: string };

const practiceModes = [
  ["deep_solve", "分步解题", "Step-by-step solving"],
  ["ask_questions", "启发式追问", "Guided questions"],
  ["deep_question", "出题", "Generate questions"],
  ["visualize", "画图理解", "Visual explanation"],
  ["math_animator", "数学动画", "Math animation"],
] as const;

export function StudioToolDirectory({
  workspace, scope, courses, modes, modelMissing, disabled, onNavigate, onMode, onSearch, onSearchRecovered,
}: {
  workspace: string; scope: string; courses: StudyCourse[]; modes: string[]; modelMissing: boolean; disabled: boolean;
  onNavigate: (event: React.MouseEvent<HTMLAnchorElement>, href: string) => void;
  onMode: (mode: string, scope?: string) => void;
  onSearch: (tool: SearchTool) => void;
  onSearchRecovered: () => void;
}) {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const words = (cn: string, en: string) => zh ? cn : en;
  const [selectCourse, setSelectCourse] = useState(false);
  const [searchTools, setSearchTools] = useState<ToolStatus[] | null>(null);
  const [readiness, setReadiness] = useState<SettingsReadinessRow[] | null>(null);
  const [searchError, setSearchError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [searchRetrying, setSearchRetrying] = useState(false);
  const searchRetry = useRef<HTMLButtonElement>(null);
  const courseId = scopedCourseId(scope);
  const needsReadiness = modes.includes("math_animator") || modes.includes("audio_overview");
  const animationReady = readiness?.some(row => row.id === "visualizer.manim_video" && row.enabled && row.available);
  const speechReady = readiness?.some(row => row.id === "catalog.tts" && USABLE_READINESS_STATES.has(row.state));
  const courseQuery = courseId ? `?course=${encodeURIComponent(courseId)}` : "";
  const item = "block min-h-9 w-full rounded-md px-2 py-2 text-left text-sm hover:bg-[var(--muted)] disabled:opacity-50";
  const heading = "px-2 pt-2 text-xs font-semibold text-[var(--studio-muted)]";

  useEffect(() => {
    const controller = new AbortController();
    void apiFetch(apiUrl("/api/tools"), { signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error("Tools unavailable");
      const data = await response.json();
      if (!controller.signal.aborted) {
        if (document.activeElement === searchRetry.current) onSearchRecovered();
        setSearchTools(data.tools ?? []);
        setSearchError(false);
      }
    }).catch(() => { if (!controller.signal.aborted) setSearchError(true); })
      .finally(() => { if (!controller.signal.aborted) setSearchRetrying(false); });
    return () => controller.abort();
  }, [attempt, onSearchRecovered]);

  useEffect(() => {
    if (!needsReadiness) return;
    let current = true;
    void fetchSettingsReadiness().then(snapshot => {
      if (current) setReadiness(snapshot.rows);
    }).catch(() => { if (current) setReadiness([]); });
    return () => { current = false; };
  }, [needsReadiness]);

  const link = (path: string, label: string) => {
    const href = scopedUrl(path, workspace);
    return <Link className={item} href={href} onClick={event => onNavigate(event, href)}>{label}</Link>;
  };
  const mode = (id: string, label: string) => modes.includes(id)
    ? <button key={id} type="button" className={item} disabled={disabled || modelMissing} onClick={() => onMode(id)}>{label}</button> : null;

  return <div className="divide-y divide-[var(--studio-border)]">
    {modelMissing && <div className="pb-1">{link("/studio/setup", words("连接模型以使用生成工具", "Connect a model for generation tools"))}</div>}
    <div className="pb-1">
      <p className={heading}>{words("解题与练习", "Problems and practice")}</p>
      {practiceModes.map(([id, cn, en]) => {
        if (id !== "math_animator" || animationReady) return mode(id, words(cn, en));
        return modes.includes(id) && animationReady === false
          ? <p key={id} className="px-2 py-2 text-sm text-[var(--studio-muted)]">{words("数学动画 · 需安装 Manim", "Math animation · Manim required")}</p> : null;
      })}
      {link(`/learning/practice${courseQuery}`, words("题库练习与错题", "Question bank and mistakes"))}
    </div>
    <div className="pb-1">
      <p className={heading}>{words("阅读与自学", "Reading and self-study")}</p>
      {modes.includes("course_study") && (
        <button type="button" className={item} disabled={disabled || modelMissing} aria-expanded={!courseId ? selectCourse : undefined}
          onClick={() => courseId ? onMode("course_study") : setSelectCourse(value => !value)}>
          {words("按课程学习", "Study from a course")}
        </button>
      )}
      {!courseId && selectCourse && (
        <label className="block space-y-1 px-2 py-1 text-sm">{words("选择一门课", "Choose a course")}
          <select className="block min-h-9 w-full rounded-lg border border-[var(--studio-border)] bg-[var(--studio-bg)]"
            value="" onChange={event => { if (event.target.value) onMode("course_study", courseScope(event.target.value)); }}>
            <option value="" disabled>{words("请选择", "Select")}</option>
            {courses.filter(course => course.status !== "archived").map(course => <option key={course.id} value={course.id}>{course.name}</option>)}
          </select>
        </label>
      )}
      {link(`/learning/reading${courseQuery}`, words("沉浸阅读 · 文档", "Immersive reading · documents"))}
      {link(`/learning/watching${courseQuery}`, words("继续视频学习", "Continue video learning"))}
    </div>
    <div className="pb-1">
      <p className={heading}>{words("查资料与研究", "Search and research")}</p>
      {searchError ? <button ref={searchRetry} type="button" className={`${item} aria-disabled:opacity-50`}
        aria-busy={searchRetrying} aria-disabled={searchRetrying}
        onClick={() => {
          if (searchRetrying) return;
          setSearchRetrying(true);
          setAttempt(value => value + 1);
        }}>
        {words("搜索工具读取失败，重试", "Could not load search tools. Retry")}
      </button> : searchTools === null ? <p className="px-2 py-1 text-sm" role="status">{words("读取搜索工具…", "Loading search tools…")}</p>
        : ([
          ["web_search", "搜网页", "Search the web"],
          ["paper_search", "查论文", "Find papers"],
        ] as const).map(([id, cn, en]) => {
          const status = searchTools.find(tool => tool.name === id);
          if (!status || status.coming_soon) return null;
          const label = words(cn, en);
          const reason = status.available ? null : toolAvailabilityCopy(status.unavailable_reason, zh ? "zh" : "en");
          return <div key={id}>{reason?.href || !status.enabled
            ? link(reason?.href ?? "/settings#tools", label + " · " + words("配置", "Configure"))
            : <button type="button" className={item} disabled={disabled || modelMissing || !status.available}
              onClick={() => onSearch(id)}>{label}{reason ? ` · ${reason.badge}` : ""}</button>}</div>;
        })}
      {modes.includes("audio_overview") && (speechReady
        ? mode("audio_overview", words("音频概览", "Audio overview"))
        : readiness && link(readinessRowHref("catalog.tts") ?? "/settings/voice", words("音频概览 · 配置语音合成", "Audio overview · Configure speech synthesis")))}
    </div>
    <div className="pb-1">
      <p className={heading}>{words("笔记与复盘", "Notes and review")}</p>
      {link(`/notebooks${courseQuery}`, words("笔记本", "Notebooks"))}
      {link(`/studio/plan${courseQuery}`, words("安排复习", "Plan a review"))}
      {link(`/studio/review${courseQuery}`, words("学习复盘", "Learning review"))}
      {link("/studio/methods", words("讲解偏好与学法", "Explanation preferences and study methods"))}
    </div>
  </div>;
}
