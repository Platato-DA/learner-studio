// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { learningLibrary, libraryItemKey } from "@/lib/learning-library";
import { activeWorkspaceId } from "@/lib/workspace-scope";
import { useCreateRequest, useLibraryFilter, workspaceName } from "@/components/learning/LibraryWorkspace";

import {
  LearningEmptyState,
  LearningErrorState,
  LearningSkeleton,
} from "@/components/learning/LearningShell";

import { readingCollectionRoute, readingFolderRoute } from "@/lib/learning-routes";

import Link from "next/link";
import InvidiousAccountFeedback from "./InvidiousAccountFeedback";
import { useRouter } from "next/navigation";
import {
  BookOpen,
  FolderOpen,
  Loader2,
  MoreHorizontal,
  Palette,
  Plus,
  Search,
  Trash2,
  TriangleAlert,
  X,
} from "lucide-react";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  deleteReadingWorkspace,
  retryReadingMaterial,
  type ReadingLibraryMaterial,
  type ReadingWorkspace,
} from "@/lib/reading-workspace-api";
import { readingFailureMessage } from "@/lib/reading-failure";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { useOutsideClick } from "@/hooks/use-outside-click";
import { notify } from "@/lib/notifications";

import {
  CourseScopeChip,
  useCourseScope,
} from "@/components/courses/CourseScope";

import { FolderDialog } from "./FolderDialog";
import { FolderGlyph } from "./FolderGlyph";
import { LibraryShell } from "./LibraryShell";
import { relativeDate } from "./shared";

type SortMode = "recent" | "name";

type FolderDialogState =
  | { mode: "create"; workspaceId: string }
  | { mode: "edit"; collection: ReadingWorkspace };

export function ReadingLibraryPage() {
  const { t, i18n } = useTranslation();
  const router = useRouter();
  const [allCollections, setCollections] = useState<ReadingWorkspace[]>([]);
  const [materials, setMaterials] = useState<ReadingLibraryMaterial[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [sort, setSort] = useState<SortMode>("recent");
  const [folderDialog, setFolderDialog] = useState<FolderDialogState | null>(
    null
  );
  const { rows: collections, picker, mixed } = useLibraryFilter(allCollections);
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ReadingWorkspace | null>(
    null
  );

  // Present when opened from a course page or a Course Study hand-off.
  const scope = useCourseScope();

  // A new collection starts where the page is; the dialog can move it to
  // another workspace, except inside a course, whose references must stay in
  // the course's own store.
  const create = useCallback(
    (workspaceId = activeWorkspaceId()) =>
      setFolderDialog({ mode: "create", workspaceId }),
    []
  );
  useCreateRequest(create);

  const refresh = useCallback(async () => {
    setError("");
    try {
      const [collectionRows, library] = await Promise.all([
        learningLibrary<ReadingWorkspace>("reading"),
        learningLibrary<ReadingLibraryMaterial>("materials"),
      ]);
      setCollections(collectionRows.items);
      setMaterials(library.items);
      if (collectionRows.unavailable_workspaces.length || library.unavailable_workspaces.length) setError(t("Some workspaces could not be loaded. Available content is shown."));
    } catch (caught) {
      // Keep whatever is on screen: an empty list would claim the user has no
      // collections, which is a different statement from "the request failed".
      setError(
        caught instanceof Error
          ? caught.message
          : t("Could not load your collections.")
      );
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Materials still being prepared, or that failed — the list page is where a
  // user looks first, so it has to say so here rather than only inside a
  // collection.
  const unsettled = useMemo(
    () =>
      materials.filter(
        material =>
          material.status === "processing" ||
          material.status === "queued" ||
          material.status === "failed"
      ),
    [materials]
  );

  // Opened inside a course, this is that course's shelf: only the collections
  // it references, and anything made here joins it. A course that references
  // none shows the empty pitch, which is now a real offer rather than a dead
  // end — creating from it attaches on the way out.
  const scopedCollections = useMemo(() => {
    if (!scope) return collections;
    const allowed = new Set(scope.refIds("reading_workspace"));
    const workspace = activeWorkspaceId();
    return collections.filter(collection =>
      allowed.has(collection.workspace_id) &&
      (collection.content_workspace_id ?? "") === workspace
    );
  }, [collections, scope]);

  const rows = useMemo(() => {
    const query = search.trim().toLocaleLowerCase(i18n.language);
    const matches = (value = "") =>
      value.toLocaleLowerCase(i18n.language).includes(query);
    const sorted = scopedCollections.filter(collection =>
      !query ||
      matches(collection.title) ||
      matches(collection.description) ||
      collection.tabs.some(({ material }) =>
        matches(material.title) || matches(material.filename) || matches(material.source_url)
      )
    );
    sorted.sort((a, b) =>
      sort === "name"
        ? a.title.localeCompare(b.title, i18n.language)
        : b.updated_at - a.updated_at
    );
    return sorted;
  }, [i18n.language, scopedCollections, search, sort]);

  // A workspace holds collections, and each collection is stored in exactly
  // one workspace: every shelf is headed by the workspace it lives in, so a
  // folder is never mistaken for the workspace around it. Shelves keep the
  // order their first folder has under the chosen sort.
  const groups = useMemo(() => {
    const byWorkspace = new Map<string, { key: string; name: string; rows: ReadingWorkspace[] }>();
    for (const row of rows) {
      const key = row.content_workspace_id ?? "";
      const group = byWorkspace.get(key) ?? { key, name: workspaceName(row, t), rows: [] };
      group.rows.push(row);
      byWorkspace.set(key, group);
    }
    return [...byWorkspace.values()];
  }, [rows, t]);

  const menuKey = (collection: ReadingWorkspace) =>
    libraryItemKey(collection, collection.workspace_id);

  return (
    <LibraryShell
      view="collections"
      collectionCount={loading ? undefined : scopedCollections.length}
      materialCount={loading ? undefined : materials.length}
      actionLabel={t("New collection")}
      onAction={() => create()}
      scopeChip={scope ? <CourseScopeChip scope={scope} /> : null}
    >
      <InvidiousAccountFeedback />
      <div className="mt-5 flex flex-col gap-3 border-b border-[var(--border)] pb-3 sm:flex-row sm:items-center">
        <div className="flex h-9 min-w-0 flex-1 items-center gap-2 rounded-lg border border-[var(--border)] px-2.5 focus-within:border-[var(--ring)] sm:max-w-[330px]">
          <Search
            size={13}
            className="shrink-0 text-[var(--muted-foreground)]"
          />
          <input
            ref={searchInputRef}
            aria-label={t("Search collections and materials")}
            value={search}
            onChange={event => setSearch(event.target.value)}
            placeholder={t("Search collections and materials")}
            className="min-w-0 flex-1 bg-transparent text-[12px] outline-none placeholder:text-[var(--muted-foreground)]"
          />
          {!!search && (
            <button
              type="button"
              onClick={() => {
                setSearch("");
                searchInputRef.current?.focus();
              }}
              aria-label={t("Clear")}
              className="-mr-1 inline-flex size-6 shrink-0 items-center justify-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--muted)]"
            >
              <X size={12} />
            </button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:ml-auto">
          {picker}
          {!loading && (
            <span role="status" className="whitespace-nowrap text-[11px] tabular-nums text-[var(--muted-foreground)]">
              {t("{{count}} collections", { count: rows.length })}
            </span>
          )}
          <div className="flex overflow-hidden rounded-md border border-[var(--border)]">
            <SortButton
              label={t("Recent")}
              active={sort === "recent"}
              onClick={() => setSort("recent")}
            />
            <SortButton
              label={t("Name")}
              active={sort === "name"}
              onClick={() => setSort("name")}
            />
          </div>
        </div>
      </div>

      {error && (
        <LearningErrorState message={error} onRetry={() => void refresh()} />
      )}

      {unsettled.map(material => (
        <UnsettledRow
          key={libraryItemKey(material, material.material_id)}
          material={material}
          onRetried={refresh}
        />
      ))}

      {loading ? (
        <LearningSkeleton />
      ) : !rows.length ? (
        // A failed request is not an empty library: showing the "no
        // collections yet" pitch on top of an error would state something we
        // do not know to be true.
        error ? null : (
          <EmptyCollections
            searching={Boolean(search.trim())}
            onCreate={() => create()}
          />
        )
      ) : (
        groups.map(group => (
          <section
            key={group.key}
            aria-label={t("Workspace {{name}}", { name: group.name })}
            className="mt-6"
          >
            <h2 className="flex items-center gap-1.5 px-1 text-[11.5px] font-medium text-[var(--muted-foreground)]">
              <FolderOpen size={13} strokeWidth={1.7} className="shrink-0" />
              <span className="truncate">{group.name}</span>
              <span className="tabular-nums opacity-70">{group.rows.length}</span>
            </h2>
            <ul className="mt-2 grid grid-cols-[repeat(auto-fill,minmax(148px,1fr))] gap-1">
              {group.rows.map(collection => (
                <FolderTile
                  key={menuKey(collection)}
                  collection={collection}
                  menuOpen={menuFor === menuKey(collection)}
                  onToggleMenu={() =>
                    setMenuFor(current =>
                      current === menuKey(collection) ? null : menuKey(collection)
                    )
                  }
                  onCloseMenu={() => setMenuFor(null)}
                  onEdit={() => {
                    setMenuFor(null);
                    setFolderDialog({ mode: "edit", collection });
                  }}
                  onDelete={() => {
                    setMenuFor(null);
                    setDeleteTarget(collection);
                  }}
                />
              ))}
              {/* Inside the course shelf, and when only one workspace is on
                  screen, the header button already says where it goes. */}
              {mixed && !scope && (
                <li>
                  <button
                    type="button"
                    onClick={() => create(group.key)}
                    className="flex h-full min-h-[128px] w-full flex-col items-center justify-center gap-2 rounded-xl text-[11.5px] text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
                  >
                    <span className="flex h-[50px] w-16 items-center justify-center rounded-lg border border-dashed border-[var(--border)]">
                      <Plus size={16} />
                    </span>
                    {t("New collection here")}
                  </button>
                </li>
              )}
            </ul>
          </section>
        ))
      )}

      {folderDialog && (
        <FolderDialog
          collection={folderDialog.mode === "edit" ? folderDialog.collection : undefined}
          workspaceId={folderDialog.mode === "create" ? folderDialog.workspaceId : ""}
          lockWorkspace={Boolean(scope)}
          onClose={() => setFolderDialog(null)}
          onSaved={async (collection, workspaceId, isCurrent) => {
            const created = folderDialog.mode === "create";
            if (created) {
              await scope?.attach("reading_workspace", collection.workspace_id, collection.title);
            }
            if (!isCurrent()) return;
            setFolderDialog(null);
            if (created) router.push(readingFolderRoute(collection.workspace_id, workspaceId));
            else void refresh();
          }}
        />
      )}

      {deleteTarget && (
        <DeleteCollectionDialog
          collection={deleteTarget}
          onClose={() => setDeleteTarget(null)}
          onDeleted={async () => {
            setDeleteTarget(null);
            await refresh();
          }}
        />
      )}
    </LibraryShell>
  );
}

function SortButton({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`min-h-7 px-2.5 py-1 text-[11px] transition-colors ${
        active
          ? "bg-[var(--muted)] font-semibold text-[var(--foreground)]"
          : "text-[var(--muted-foreground)]"
      }`}
    >
      {label}
    </button>
  );
}

function FolderTile({
  collection,
  menuOpen,
  onToggleMenu,
  onCloseMenu,
  onEdit,
  onDelete,
}: {
  collection: ReadingWorkspace;
  menuOpen: boolean;
  onToggleMenu: () => void;
  onCloseMenu: () => void;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const { t, i18n } = useTranslation();
  const tileRef = useRef<HTMLLIElement>(null);
  const menuTriggerRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  useOutsideClick(tileRef, menuOpen, onCloseMenu);
  const files = collection.tabs.length;
  const preparing = collection.tabs.some(
    tab =>
      tab.material.status === "processing" || tab.material.status === "queued"
  );
  const contentWorkspace = collection.content_workspace_id ?? "";

  return (
    <li
      ref={tileRef}
      className="relative"
      onKeyDown={event => {
        if (event.key !== "Escape" || !menuOpen) return;
        event.stopPropagation();
        onCloseMenu();
        menuTriggerRef.current?.focus();
      }}
    >
      <Link
        href={readingFolderRoute(collection.workspace_id, contentWorkspace)}
        className="flex h-full flex-col items-center rounded-xl px-2.5 pb-3 pt-4 text-center transition hover:bg-[var(--secondary)] focus-visible:bg-[var(--secondary)] focus-visible:outline-none"
      >
        <span className="relative">
          <FolderGlyph color={collection.color} files={files} size={64} />
          {preparing && (
            <Loader2
              size={13}
              className="absolute bottom-1 right-1 animate-spin text-white"
              aria-label={t("Preparing")}
            />
          )}
        </span>
        <span className="mt-2.5 line-clamp-2 max-w-full break-words text-[13px] font-medium leading-snug text-[var(--foreground)]">
          {collection.title}
        </span>
        <span className="mt-0.5 max-w-full truncate text-[11px] text-[var(--muted-foreground)]">
          {[
            files
              ? t("{{count}} files", { count: files })
              : t("Empty"),
            relativeDate(collection.updated_at, i18n.language),
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </Link>
      <button
        ref={menuTriggerRef}
        type="button"
        onClick={onToggleMenu}
        aria-label={t("Collection menu")}
        aria-expanded={menuOpen}
        aria-controls={menuOpen ? menuId : undefined}
        className="absolute right-1.5 top-1.5 flex size-8 items-center justify-center rounded-md text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] aria-expanded:bg-[var(--muted)]"
      >
        <MoreHorizontal size={14} />
      </button>
      {menuOpen && (
          <div
            id={menuId}
            role="group"
            aria-label={t("Collection menu")}
            className="absolute right-1.5 top-9 z-20 w-44 rounded-lg border border-[var(--border)] bg-[var(--card)] p-1 text-[12px] shadow-md dark:bg-[var(--popover)]"
          >
            <Link
              href={readingCollectionRoute(collection.workspace_id, contentWorkspace)}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left hover:bg-[var(--muted)]"
            >
              <BookOpen size={12} />
              {t("Start reading")}
            </Link>
            <button
              type="button"
              onClick={() => {
                menuTriggerRef.current?.focus();
                onEdit();
              }}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left hover:bg-[var(--muted)]"
            >
              <Palette size={12} />
              {t("Rename or recolor")}
            </button>
            <button
              type="button"
              onClick={() => {
                menuTriggerRef.current?.focus();
                onDelete();
              }}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-[var(--destructive)] hover:bg-[var(--muted)]"
            >
              <Trash2 size={12} />
              {t("Delete collection")}
            </button>
          </div>
      )}
    </li>
  );
}

function UnsettledRow({
  material,
  onRetried,
}: {
  material: ReadingLibraryMaterial;
  onRetried: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [retrying, setRetrying] = useState(false);
  const failed = material.status === "failed";

  return (
    <div className="mt-3 flex items-center gap-3 rounded-lg border border-[var(--border)] px-3 py-2.5">
      {failed ? (
        <TriangleAlert
          size={13}
          className="shrink-0 text-[var(--destructive)]"
        />
      ) : (
        <Loader2
          size={13}
          className="shrink-0 animate-spin text-[var(--primary)]"
        />
      )}
      <span className="min-w-0 flex-1 truncate text-[11.5px]">
        {failed
          ? t("{{title}} could not be prepared", { title: material.title })
          : t("Preparing {{title}}", { title: material.title })}
        {failed && readingFailureMessage(material, t) ? (
          <span className="ml-1.5 text-[10.5px] text-[var(--muted-foreground)]">
            {readingFailureMessage(material, t)}
          </span>
        ) : null}
      </span>
      {!failed && (
        <>
          <span className="hidden h-[3px] w-32 shrink-0 overflow-hidden rounded-full bg-[var(--muted)] sm:block" aria-hidden="true">
            <span
              className="block h-full origin-left bg-[var(--primary)] transition-transform duration-[var(--motion-fast)] ease-[var(--motion-ease-out)]"
              style={{ transform: `scaleX(${Math.min(100, Math.max(0, material.progress)) / 100})` }}
            />
          </span>
          <span className="shrink-0 text-[10.5px] tabular-nums text-[var(--muted-foreground)]">
            {material.progress}%
          </span>
        </>
      )}
      {failed && (
        <button
          type="button"
          disabled={retrying}
          onClick={() => {
            setRetrying(true);
            void retryReadingMaterial(material.material_id, material.content_workspace_id ?? "")
              .then(onRetried)
              .catch(caught => notify(
                caught instanceof Error ? caught.message : t("Try importing this material again."),
                { tone: "error" },
              ))
              .finally(() => setRetrying(false));
          }}
          className="shrink-0 text-[11px] font-semibold text-[var(--primary)] disabled:opacity-50"
        >
          {retrying ? t("Retrying…") : t("Retry")}
        </button>
      )}
    </div>
  );
}

function EmptyCollections({
  searching,
  onCreate,
}: {
  searching: boolean;
  onCreate: () => void;
}) {
  const { t } = useTranslation();
  return (
    <LearningEmptyState
      title={searching ? t("Nothing matches that.") : t("No collections yet")}
      description={
        !searching &&
        t(
          "A collection is one reading task: a paper with its survey, every lecture of a course, a few chapters of a book. Everything in it shares the same conversations and annotations."
        )
      }
      action={
        !searching && (
          <button
            type="button"
            onClick={onCreate}
            className="inline-flex h-8 items-center rounded-lg bg-[var(--primary)] px-3.5 text-xs font-semibold text-[var(--primary-foreground)]"
          >
            {t("New collection")}
          </button>
        )
      }
    />
  );
}

export function DeleteCollectionDialog({
  collection,
  onClose,
  onDeleted,
}: {
  collection: ReadingWorkspace;
  onClose: () => void;
  onDeleted: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");

  return (
    <ConfirmDialog
      open
      title={t("Delete collection")}
      confirmLabel={t("Delete")}
      busy={working}
      busyLabel={t("Deleting…")}
      tone="danger"
      onCancel={onClose}
      onConfirm={() => {
        setWorking(true);
        setError("");
        void deleteReadingWorkspace(collection.workspace_id, collection.content_workspace_id ?? "")
          .then(onDeleted)
          .catch(caught => setError(caught instanceof Error ? caught.message : t("Delete failed")))
          .finally(() => setWorking(false));
      }}
    >
        <p>
          {t(
            "“{{title}}” and its reading conversations will be deleted. The {{count}} materials in it stay in your library.",
            {
              title: collection.title,
              count: collection.tabs.length,
            }
          )}
        </p>
        {error && (
          <p role="alert" className="mt-3 text-[var(--destructive)]">{error}</p>
        )}
    </ConfirmDialog>
  );
}
