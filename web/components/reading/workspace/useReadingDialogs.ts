// Dialog state extracted from DeepTutor v1.6.15 ReadingWorkspace and modified for Learner Studio; see NOTICE.
"use client";

import { useCallback, useState } from "react";
import { useCloseOnNavigation } from "@/hooks/useCloseOnNavigation";
import type { ReadingLibraryMaterial } from "@/lib/reading-workspace-api";

/** Keep the reader's dialog state with its owner while dialog content loads on demand. */
export function useReadingDialogs(notesOpen: boolean, closeNotes: () => void) {
  const [showLinker, setShowLinker] = useState(false);
  const [showNotebook, setShowNotebook] = useState(false);
  const [showAddSource, setShowAddSource] = useState(false);
  const [showRename, setShowRename] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<ReadingLibraryMaterial | null>(null);
  // The companion registers this callback in its memoised workspace menu.
  const openLinker = useCallback(() => setShowLinker(true), []);

  const open = showAddSource || showLinker || showNotebook || showRename || Boolean(removeTarget) || notesOpen;
  useCloseOnNavigation(open, () => {
    setShowAddSource(false);
    setShowLinker(false);
    setShowNotebook(false);
    setShowRename(false);
    setRemoveTarget(null);
    closeNotes();
  });

  return {
    showLinker, setShowLinker, openLinker,
    showNotebook, setShowNotebook,
    showAddSource, setShowAddSource,
    showRename, setShowRename,
    removeTarget, setRemoveTarget,
  };
}
