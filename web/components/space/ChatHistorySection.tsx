// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { pageGridClass } from '@/components/layout/FeaturePage'
import { navigateTask } from "@/lib/workspace-scope";
import { sessionWorkspaceId } from "@/lib/session-api";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  History,
  Loader2,
  RefreshCw,
  Search,
  type LucideIcon,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import OrganizedSessionList from "@/components/courses/OrganizedSessionList";
import ArchivedConversations from "@/components/space/ArchivedConversations";
import SpaceSectionHeader from "@/components/space/SpaceSectionHeader";
import { useAppShell } from "@/context/AppShellContext";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { recoveryPrincipal, recoveryPrincipalEpoch } from "@/lib/recovery-principal";
import {
  fetchMasteryTopicIndex,
  type MasteryTopicLabel,
} from "@/lib/learning-api";
import { sessionRoute } from "@/lib/mastery-session";
import { listCourses, type StudyCourse } from "@/lib/courses-api";
import {
  fetchReadingCollectionIndex,
  type ReadingCollectionLabel,
} from "@/lib/reading-workspace-api";
import { collectArchivedConversations } from "@/lib/session-archive";
import { notifySessionsChanged } from "@/lib/session-events";
import {
  deleteSession,
  listAllSessions,
  searchAllSessions,
  updateSessionTitle,
  updateSessionOrganization,
  type SessionOrganizationPatch,
  type SessionSearchResult,
  type SessionSummary,
} from "@/lib/session-api";

/**
 * The learning space's conversation history: search, filter, and the archive.
 *
 * A conversation reopens on the surface it was held in (see ``sessionRoute``),
 * not always in the main chat. This page used to send everything to `/chat`,
 * which for a reading conversation meant reopening it with its material closed
 * and its citations pointing at a document that is not on screen.
 */
export interface ChatHistorySectionProps {
  icon?: LucideIcon;
  title?: string;
  description?: string;
}

export default function ChatHistorySection(props: ChatHistorySectionProps = {}) {
  const auth = useAuthStatus();
  if (auth.loading || !auth.statusAvailable || !recoveryPrincipal()) return null;

  const accountEpoch = recoveryPrincipalEpoch();
  return <AccountChatHistorySection key={accountEpoch} accountEpoch={accountEpoch} {...props} />;
}

function AccountChatHistorySection({
  icon,
  title,
  description,
  accountEpoch,
}: ChatHistorySectionProps & { accountEpoch: number }) {
  const basePath = "/chat";
  const { t } = useTranslation();
  const router = useRouter();
  const { activeSessionId, setActiveSessionId } = useAppShell();
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [masteryTopics, setMasteryTopics] = useState<MasteryTopicLabel[]>([]);
  const [readingCollections, setReadingCollections] = useState<
    ReadingCollectionLabel[]
  >([]);
  const [loading, setLoading] = useState(true);
  const [restoringId, setRestoringId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SessionSearchResult[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState(false);
  const [searchVersion, setSearchVersion] = useState(0);
  const searchGenerationRef = useRef(0);
  const [courses, setCourses] = useState<StudyCourse[]>([]);
  const [coursesError, setCoursesError] = useState(false);
  const [courseFilter, setCourseFilter] = useState("all");
  const [kindFilter, setKindFilter] = useState("all");
  const [archiveFilter, setArchiveFilter] = useState("active");
  const isCurrentAccount = useCallback(
    () => recoveryPrincipalEpoch() === accountEpoch,
    [accountEpoch],
  );

  // ``quiet`` refetches without swapping the panel for its skeleton: a restore
  // acts on one row and says so on that row, so blanking the whole archive
  // underneath it would be the only thing the eye followed.
  const load = useCallback(async (force = false, quiet = false) => {
    if (!isCurrentAccount()) return;
    if (!quiet) setLoading(true);
    try {
      // Topic and collection labels only name which surface an archived
      // conversation came from, so losing them costs that line, never the
      // conversation.
      const [nextSessions, nextTopics, nextCollections] = await Promise.all([
        listAllSessions({ force, allWorkspaces: true }),
        fetchMasteryTopicIndex().catch(() => [] as MasteryTopicLabel[]),
        fetchReadingCollectionIndex().catch(
          () => [] as ReadingCollectionLabel[],
        ),
      ]);
      if (!isCurrentAccount()) return;
      setSessions(nextSessions);
      setMasteryTopics(nextTopics);
      setReadingCollections(nextCollections);
    } catch {
      // A failed refresh can keep the last index for this account.
    } finally {
      if (!quiet && isCurrentAccount()) setLoading(false);
    }
  }, [isCurrentAccount]);

  const reload = useCallback(
    async (force = false, quiet = false) => {
      await load(force, quiet);
      if (isCurrentAccount()) setSearchVersion((version) => version + 1);
    },
    [isCurrentAccount, load],
  );

  useEffect(() => {
    void load(true);
  }, [load]);

  useEffect(() => {
    let cancelled = false;
    setCoursesError(false);
    listCourses()
      .then((nextCourses) => {
        if (!cancelled && isCurrentAccount()) setCourses(nextCourses);
      })
      .catch(() => {
        if (!cancelled && isCurrentAccount()) {
          setCourses([]);
          setCoursesError(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isCurrentAccount]);

  useEffect(() => {
    if (
      courseFilter !== "all" &&
      courseFilter !== "unclassified" &&
      !courses.some((course) => course.id === courseFilter)
    ) {
      setCourseFilter("all");
    }
  }, [courseFilter, courses]);

  useEffect(() => {
    const generation = ++searchGenerationRef.current;
    const isCurrentSearch = () =>
      isCurrentAccount() && generation === searchGenerationRef.current;
    const term = query.trim();
    setSearchError(false);
    if (!term) {
      setSearchResults([]);
      setSearchLoading(false);
      return;
    }

    setSearchResults([]);
    setSearchLoading(true);
    let controller: AbortController | null = null;
    const timer = window.setTimeout(() => {
      if (!isCurrentSearch()) return;
      controller = new AbortController();
      searchAllSessions(term, controller.signal, { allWorkspaces: true })
        .then((results) => {
          if (!isCurrentSearch()) return;
          setSearchResults(results);
        })
        .catch((error: unknown) => {
          if (error instanceof DOMException && error.name === "AbortError")
            return;
          if (!isCurrentSearch()) return;
          setSearchResults([]);
          setSearchError(true);
        })
        .finally(() => {
          if (isCurrentSearch()) setSearchLoading(false);
        });
    }, 300);

    return () => {
      window.clearTimeout(timer);
      controller?.abort();
      searchGenerationRef.current += 1;
    };
  }, [isCurrentAccount, query, searchVersion]);

  const filteredSessions = useMemo(() => {
    const source = query.trim() ? searchResults : sessions;
    return source.filter((session) => {
      const prefs = session.preferences ?? {};
      if (archiveFilter === "active" && prefs.archived) return false;
      if (archiveFilter === "archived" && !prefs.archived) return false;
      if (courseFilter === "unclassified" && prefs.course_id) return false;
      if (
        courseFilter !== "all" &&
        courseFilter !== "unclassified" &&
        prefs.course_id !== courseFilter
      )
        return false;
      if (kindFilter === "chat" && prefs.session_kind === "selection_tutor")
        return false;
      if (
        kindFilter === "selection_tutor" &&
        prefs.session_kind !== "selection_tutor"
      )
        return false;
      return true;
    });
  }, [archiveFilter, courseFilter, kindFilter, query, searchResults, sessions]);

  const handleSelect = useCallback(
    (sessionId: string) => {
      if (!isCurrentAccount()) return;
      setActiveSessionId(sessionId);
      const session = filteredSessions.find(
        (item) => item.session_id === sessionId,
      );
      navigateTask(session ? sessionRoute(session) : `${basePath}/${sessionId}`, router.push);
    },
    [basePath, filteredSessions, isCurrentAccount, router, setActiveSessionId],
  );

  const handleRename = useCallback(
    async (sessionId: string, title: string) => {
      if (!isCurrentAccount()) return;
      await updateSessionTitle(
        sessionId,
        title,
        sessionWorkspaceId(
          filteredSessions.find((item) => item.session_id === sessionId),
        ),
      );
      await reload(true);
    },
    [filteredSessions, isCurrentAccount, reload],
  );

  const handleDelete = useCallback(
    async (sessionId: string) => {
      if (!isCurrentAccount()) return;
      await deleteSession(
        sessionId,
        sessionWorkspaceId(
          filteredSessions.find((item) => item.session_id === sessionId),
        ),
      );
      if (!isCurrentAccount()) return;
      if (activeSessionId === sessionId) setActiveSessionId(null);
      setSessions((prev) =>
        prev.filter((session) => session.session_id !== sessionId),
      );
      setSearchResults((prev) =>
        prev.filter((session) => session.session_id !== sessionId),
      );
      setSearchVersion((version) => version + 1);
    },
    [activeSessionId, filteredSessions, isCurrentAccount, setActiveSessionId],
  );

  // The archived view is built from the same filtered set as the list, so the
  // search box and the type filter still narrow it.
  const archiveBuckets = useMemo(
    () =>
      collectArchivedConversations({
        sessions: filteredSessions,
        masteryTopics,
        readingCollections,
      }),
    [filteredSessions, masteryTopics, readingCollections],
  );

  const handleRestore = useCallback(
    async (sessionId: string) => {
      if (!isCurrentAccount()) return;
      setRestoringId(sessionId);
      try {
        await updateSessionOrganization(
          sessionId,
          { archived: false },
          sessionWorkspaceId(
            filteredSessions.find((item) => item.session_id === sessionId),
          ),
        );
        // Restoring cascades to the tutor threads under the conversation, so
        // the server's own list is what says which rows are left.
        await reload(true, true);
        if (isCurrentAccount()) notifySessionsChanged();
      } finally {
        if (isCurrentAccount()) setRestoringId(null);
      }
    },
    [filteredSessions, isCurrentAccount, reload],
  );

  const handleOrganize = useCallback(
    async (sessionId: string, patch: SessionOrganizationPatch) => {
      if (!isCurrentAccount()) return;
      await updateSessionOrganization(
        sessionId,
        patch,
        sessionWorkspaceId(
          filteredSessions.find((item) => item.session_id === sessionId),
        ),
      );
      await reload(true);
      // Archiving or restoring here changes what the sidebar beside this page
      // is allowed to show, and that list was fetched when the shell mounted.
      if (isCurrentAccount()) notifySessionsChanged();
    },
    [filteredSessions, isCurrentAccount, reload],
  );

  const HeaderIcon = icon ?? History;
  const headerTitle = title ?? t("Chat History");
  const headerDescription =
    description ??
    t(
      "Browse, rename, delete, and reopen previous conversations from your learning space.",
    );

  return (
    <div className="space-y-6">
      <SpaceSectionHeader
        title={headerTitle}
        description={headerDescription}
        meta={
          <span className="rounded-full border border-[var(--border)] bg-[var(--card)] px-2 py-0.5 text-[10.5px] font-medium text-[var(--muted-foreground)]">
            {sessions.length} {t("conversations")}
          </span>
        }
        action={
          <button
            type="button"
            onClick={() => void reload(true)}
            disabled={loading || searchLoading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)]/50 px-3 py-1.5 text-[12px] font-medium text-[var(--muted-foreground)] transition-colors hover:border-[var(--border)] hover:text-[var(--foreground)] disabled:opacity-40"
          >
            {loading || searchLoading ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <RefreshCw className="h-3 w-3" />
            )}
            {t("Refresh")}
          </button>
        }
      />

      <section className="rounded-2xl border border-[var(--border)] bg-[var(--card)] shadow-sm">
        <div className="border-b border-[var(--border)]/60 px-4 py-3">
          <label className="flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-[13px] text-[var(--muted-foreground)] focus-within:border-[var(--ring)]">
            <Search size={14} strokeWidth={1.7} />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              maxLength={200}
              placeholder={t("Search chat history...")}
              className="min-w-0 flex-1 bg-transparent text-[13px] text-[var(--foreground)] outline-none placeholder:text-[var(--muted-foreground)]/55"
            />
          </label>
          <div className={`mt-2 ${pageGridClass(3)}`}>
            <label className="sr-only" htmlFor="history-course-filter">
              {t("Filter by course")}
            </label>
            <select
              id="history-course-filter"
              value={courseFilter}
              disabled={coursesError}
              onChange={(event) => setCourseFilter(event.target.value)}
              className="rounded-lg border border-[var(--border)] bg-[var(--background)] px-2.5 py-1.5 text-[12px] text-[var(--foreground)] outline-none focus:border-[var(--ring)] disabled:opacity-60"
            >
              <option value="all">
                {coursesError ? t("Course filter unavailable") : t("All courses")}
              </option>
              <option value="unclassified">{t("Unclassified")}</option>
              {courses
                .filter((course) => course.status !== "archived")
                .map((course) => (
                  <option key={course.id} value={course.id}>
                    {course.name}
                  </option>
                ))}
            </select>
            <label className="sr-only" htmlFor="history-kind-filter">
              {t("Filter by conversation type")}
            </label>
            <select
              id="history-kind-filter"
              value={kindFilter}
              onChange={(event) => setKindFilter(event.target.value)}
              className="rounded-lg border border-[var(--border)] bg-[var(--background)] px-2.5 py-1.5 text-[12px] text-[var(--foreground)] outline-none focus:border-[var(--ring)]"
            >
              <option value="all">{t("All conversation types")}</option>
              <option value="chat">{t("Main conversations")}</option>
              <option value="selection_tutor">{t("Tutor threads")}</option>
            </select>
            <label className="sr-only" htmlFor="history-archive-filter">
              {t("Filter by archive status")}
            </label>
            <select
              id="history-archive-filter"
              value={archiveFilter}
              onChange={(event) => setArchiveFilter(event.target.value)}
              className="rounded-lg border border-[var(--border)] bg-[var(--background)] px-2.5 py-1.5 text-[12px] text-[var(--foreground)] outline-none focus:border-[var(--ring)]"
            >
              <option value="active">{t("Active")}</option>
              <option value="archived">{t("Archived")}</option>
              <option value="all">{t("Active and archived")}</option>
            </select>
          </div>
          {coursesError ? (
            <p className="mt-1.5 text-[11.5px] text-[var(--muted-foreground)]">
              {t("Courses could not be loaded, so all conversations remain visible.")}
            </p>
          ) : null}
        </div>

        <div className="px-3 py-3">
          {loading || searchLoading ? (
            <div className="space-y-2 p-2">
              {[0, 1, 2, 3].map((item) => (
                <div
                  key={item}
                  className="h-8 animate-pulse rounded bg-[var(--muted)]/45"
                />
              ))}
            </div>
          ) : searchError ? (
            <div role="alert" className="flex items-center justify-between gap-3 px-2 py-4 text-[12.5px] text-[var(--muted-foreground)]">
              <p>{t("Could not search chat history. Try again.")}</p>
              <button
                type="button"
                onClick={() => setSearchVersion((version) => version + 1)}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-[var(--border)] px-2.5 py-1.5 text-[12px] font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]"
              >
                <RefreshCw size={13} strokeWidth={1.8} />
                {t("Retry")}
              </button>
            </div>
          ) : archiveFilter === "archived" ? (
            <ArchivedConversations
              buckets={archiveBuckets}
              restoringId={restoringId}
              onOpen={handleSelect}
              onRestore={handleRestore}
            />
          ) : (
            <OrganizedSessionList
              sessions={filteredSessions}
              courses={courses}
              activeSessionId={activeSessionId}
              onSelect={handleSelect}
              onRename={handleRename}
              onDelete={handleDelete}
              onOrganize={handleOrganize}
            />
          )}
        </div>
      </section>
    </div>
  );
}
