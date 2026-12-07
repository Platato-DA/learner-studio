"use client";

import { useCloseOnNavigation } from "@/hooks/useCloseOnNavigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { BookOpen, FileText, Search, Settings, X } from "lucide-react";
import { useTranslation } from "react-i18next";

import { trapDialogTab } from "@/lib/dialog-focus";
import { listCourses, type StudyCourse } from "@/lib/courses-api";
import { scopedUrl } from "@/lib/workspace-scope";
import { studioWorkspace } from "./studio-navigation";

type PaletteGroup = "pages" | "settings" | "courses";

interface StaticPaletteRoute {
  id: string;
  href: string;
  group: Exclude<PaletteGroup, "courses">;
  label: { zh: string; en: string };
  keywords: string;
}

interface PaletteItem {
  id: string;
  href: string;
  group: PaletteGroup;
  label: { zh: string; en: string };
  keywords: string;
}

export const COMMAND_PALETTE_STATIC_ROUTES: readonly StaticPaletteRoute[] = [
  { id: "new-chat", href: "/chat?scope=general&from=studio", group: "pages", label: { zh: "新对话", en: "New chat" }, keywords: "ask new chat question 提问 新对话 问答" },
  { id: "today", href: "/studio", group: "pages", label: { zh: "今日学习", en: "Today’s learning" }, keywords: "today studio home 今日 学习 首页" },
  { id: "courses", href: "/courses", group: "pages", label: { zh: "课程", en: "Courses" }, keywords: "courses classes 课程" },
  { id: "tasks", href: "/tasks", group: "pages", label: { zh: "任务", en: "Tasks" }, keywords: "tasks todo 任务 待办" },
  { id: "plan-review", href: "/studio/plan", group: "pages", label: { zh: "计划与复盘", en: "Plan & review" }, keywords: "plan review calendar 计划 复盘" },
  { id: "personalized-learning", href: "/learning", group: "pages", label: { zh: "个性化学习", en: "Personalized learning" }, keywords: "learning reading mastery 个性化 学习" },
  { id: "knowledge-hub", href: "/knowledge-bases", group: "pages", label: { zh: "知识中心", en: "Knowledge hub" }, keywords: "knowledge bases documents 知识 中心 知识库" },
  { id: "learning-records", href: "/space/chat-history", group: "pages", label: { zh: "学习记录", en: "Learning records" }, keywords: "history records conversations 学习 记录 历史" },
  { id: "extensions", href: "/space", group: "pages", label: { zh: "扩展", en: "Extensions" }, keywords: "space extensions tools 扩展 工具" },

  { id: "settings", href: "/settings", group: "settings", label: { zh: "设置", en: "Settings" }, keywords: "settings preferences 设置" },
  { id: "settings-models", href: "/settings/llm", group: "settings", label: { zh: "模型", en: "Models" }, keywords: "models llm language models 模型 语言模型" },
  { id: "settings-appearance", href: "/settings/appearance", group: "settings", label: { zh: "外观", en: "Appearance" }, keywords: "appearance theme 外观 主题" },
  { id: "settings-about", href: "/settings/about", group: "settings", label: { zh: "关于", en: "About" }, keywords: "about help version 关于 帮助" },
];

function editableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  return Boolean(target.closest(
    'input, textarea, select, [contenteditable="true"], [role="textbox"], [role="searchbox"]',
  ));
}

export default function CommandPalette() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { i18n } = useTranslation();
  const workspace = studioWorkspace(searchParams);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [courseResult, setCourseResult] = useState<{ workspace: string; courses: StudyCourse[] } | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const zh = i18n?.language?.toLowerCase().startsWith("zh");
  const text = useCallback((zhText: string, enText: string) => zh ? zhText : enText, [zh]);

  const openPalette = useCallback(() => {
    setQuery("");
    setActiveIndex(0);
    setOpen(true);
  }, []);
  const closePalette = useCallback(() => setOpen(false), []);
  useCloseOnNavigation(open, closePalette);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      const key = event.key.toLowerCase();
      if ((event.metaKey || event.ctrlKey) && key === "k") {
        event.preventDefault();
        if (open) closePalette();
        else openPalette();
        return;
      }
      if (!open && event.key === "/" && !event.metaKey && !event.ctrlKey && !event.altKey && !editableTarget(event.target)) {
        event.preventDefault();
        openPalette();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, openPalette, closePalette]);

  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement;
    inputRef.current?.focus({ preventScroll: true });
    inputRef.current?.select();
    return () => {
      if (previous instanceof HTMLElement) previous.focus({ preventScroll: true });
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let current = true;
    void listCourses({ workspaceId: workspace })
      .then((result) => {
        if (current) {
          setCourseResult({
            workspace,
            courses: result.filter((course) => course.status !== "archived"),
          });
        }
      })
      .catch(() => {
        // Navigation must stay useful when the local course API is unavailable.
        if (current) setCourseResult({ workspace, courses: [] });
      });
    return () => { current = false };
  }, [open, workspace]);

  const courses = useMemo(() => courseResult?.workspace === workspace ? courseResult.courses : [], [courseResult, workspace]);
  const entries = useMemo<PaletteItem[]>(() => [
    ...COMMAND_PALETTE_STATIC_ROUTES,
    ...courses.map((course) => ({
      id: `course:${course.id}`,
      href: `/courses/${encodeURIComponent(course.id)}`,
      group: "courses" as const,
      label: { zh: course.name, en: course.name },
      keywords: `${course.name} ${course.description} ${course.kind === "goal" ? "goal 目标" : "course 课程"}`,
    })),
  ], [courses]);

  const needle = query.trim().toLocaleLowerCase();
  const filtered = useMemo(() => {
    if (!needle) return entries;
    return entries.filter((entry) => [
      entry.label.zh,
      entry.label.en,
      entry.keywords,
      entry.href,
    ].join(" ").toLocaleLowerCase().includes(needle));
  }, [entries, needle]);
  const selectedIndex = filtered.length ? Math.min(activeIndex, filtered.length - 1) : 0;

  const destination = useCallback((href: string) => workspace ? scopedUrl(href, workspace) : href, [workspace]);
  const choose = useCallback((entry: PaletteItem) => {
    closePalette();
    router.push(destination(entry.href));
  }, [closePalette, destination, router]);

  if (!open) return null;

  const groupName = (group: PaletteGroup) => {
    if (group === "courses") return text("课程", "Courses");
    if (group === "settings") return text("设置", "Settings");
    return text("页面", "Pages");
  };

  const onDialogKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      closePalette();
      return;
    }
    if (event.key === "Tab" && dialogRef.current) {
      trapDialogTab(dialogRef.current, event.nativeEvent);
      return;
    }
    if (!filtered.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      setActiveIndex((selectedIndex + delta + filtered.length) % filtered.length);
      return;
    }
    if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      setActiveIndex(event.key === "Home" ? 0 : filtered.length - 1);
      return;
    }
    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      choose(filtered[selectedIndex]);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[80] bg-black/28 p-4 backdrop-blur-[2px] sm:p-[8vh]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) closePalette();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="command-palette-title"
        className="mx-auto flex max-h-[72vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-[var(--studio-border)] bg-[var(--studio-surface)] text-[var(--studio-ink)] shadow-2xl"
        onKeyDown={onDialogKeyDown}
      >
        <h2 id="command-palette-title" className="sr-only">{text("命令面板", "Command palette")}</h2>
        <div className="flex shrink-0 items-center gap-2 border-b border-[var(--studio-border)] px-4 py-3">
          <Search size={17} aria-hidden className="shrink-0 text-[var(--studio-muted)]" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => { setQuery(event.target.value); setActiveIndex(0); }}
            role="combobox"
            aria-expanded="true"
            aria-controls="command-palette-results"
            aria-activedescendant={filtered.length ? `command-palette-option-${selectedIndex}` : undefined}
            aria-label={text("搜索页面、设置和课程", "Search pages, settings, and courses")}
            placeholder={text("搜索页面、设置和课程…", "Search pages, settings, and courses…")}
            className="min-h-10 min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-[var(--studio-muted)]/75"
          />
          <button
            type="button"
            onClick={closePalette}
            aria-label={text("关闭", "Close")}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-[var(--studio-muted)] hover:bg-[var(--studio-accent-wash)] hover:text-[var(--studio-ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--studio-accent)]"
          >
            <X size={17} aria-hidden />
          </button>
        </div>

        <div id="command-palette-results" role="listbox" aria-label={text("导航结果", "Navigation results")} className="min-h-0 flex-1 overflow-y-auto p-2">
          {filtered.map((entry, index) => {
            const Icon = entry.group === "courses" ? BookOpen : entry.group === "settings" ? Settings : FileText;
            const selected = index === selectedIndex;
            return (
              <button
                key={entry.id}
                id={`command-palette-option-${index}`}
                type="button"
                role="option"
                aria-selected={selected}
                tabIndex={-1}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => choose(entry)}
                className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left outline-none ${selected ? "bg-[var(--studio-accent-wash)]" : "hover:bg-[var(--studio-accent-wash)]/65"}`}
              >
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[var(--studio-border)] text-[var(--studio-muted)]">
                  <Icon size={15} aria-hidden />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{zh ? entry.label.zh : entry.label.en}</span>
                  <span className="block truncate text-xs text-[var(--studio-muted)]">{entry.href}</span>
                </span>
                <span className="shrink-0 rounded-full border border-[var(--studio-border)] px-2 py-0.5 text-[11px] text-[var(--studio-muted)]">
                  {groupName(entry.group)}
                </span>
              </button>
            );
          })}
          {!filtered.length ? (
            <p role="status" className="px-3 py-8 text-center text-sm text-[var(--studio-muted)]">
              {text("没有匹配的页面。", "No matching pages.")}
            </p>
          ) : null}
        </div>

        <div className="shrink-0 border-t border-[var(--studio-border)] px-4 py-2 text-xs text-[var(--studio-muted)]">
          <span aria-hidden>{"↑↓"}</span> {text("选择", "Select")} · <span aria-hidden>{"Enter"}</span> {text("打开", "Open")} · <span aria-hidden>{"Esc"}</span> {text("关闭", "Close")}
        </div>
      </div>
    </div>
  );
}
