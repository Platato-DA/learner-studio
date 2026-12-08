// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { knowledgeBaseRef, kbUsesSelectedReading } from "@/lib/knowledge-helpers";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { useDevice } from "@/hooks/useDevice";
import { knowledgeFileRevision, subscribeKnowledgeFileChanges } from "@/lib/knowledge-file-events";
import {
  knowledgeBaseFilePath,
  knowledgeBaseFilePreviewTextPath,
  type KnowledgeBaseFile,
} from "@/features/knowledge/api/files";
import type { KnowledgeBase } from "@/lib/knowledge-helpers";
import type { TaskState } from "@/hooks/useKnowledgeProgress";
import type { FilePreviewSource } from "@/components/chat/preview/previewerFor";
import { useCollapsiblePanel } from "@/hooks/useCollapsiblePanel";
import KbDocumentList from "./KbDocumentList";
import KbFilePreview from "./KbFilePreview";
import KbVisualCoverage from "./KbVisualCoverage";

interface KbFilesTabProps {
  kb: KnowledgeBase;
  task?: TaskState;
}

/**
 * Master-detail view for the "Files" tab: list of raw documents on the
 * left, inline preview pane on the right. Both the parent KB list (in
 * `/knowledge-bases`) and this file list can be collapsed to icon-only strips
 * to reclaim horizontal space for the actual preview content.
 */
export default function KbFilesTab({ kb, task }: KbFilesTabProps) {
  const kbRef = knowledgeBaseRef(kb);
  const { isMobile } = useDevice();
  const subscribeFiles = useCallback((onChange: () => void) => subscribeKnowledgeFileChanges(change => {
    if (change.kbRef === kbRef) onChange();
  }), [kbRef]);
  const getRevision = useCallback(() => knowledgeFileRevision(kbRef), [kbRef]);
  const fileRevision = useSyncExternalStore(subscribeFiles, getRevision, () => 0);
  const [mobileView, setMobileView] = useState<"files" | "preview">("files");
  const [selectedRevision, setSelectedRevision] = useState(fileRevision);
  const [selectedFile, setSelectedFile] = useState<KnowledgeBaseFile | null>(
    null,
  );
  const fileListPanel = useCollapsiblePanel("knowledge-file-list");
  if (selectedRevision !== fileRevision) {
    setSelectedRevision(fileRevision);
    setSelectedFile(null);
    setMobileView("files");
  }

  // Bump refreshKey when the active create/upload task settles so newly
  // indexed files appear automatically.
  const taskExecuting = task?.executing === true;
  const [refreshKey, setRefreshKey] = useState(0);
  useEffect(() => {
    if (!taskExecuting) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setRefreshKey((n) => n + 1);
    }
  }, [taskExecuting]);

  const previewSource = useMemo<FilePreviewSource | null>(() => {
    if (!selectedFile) return null;
    return {
      filename: selectedFile.name,
      mimeType: selectedFile.mime_type ?? undefined,
      url: knowledgeBaseFilePath(kbRef, selectedFile.name),
      extractedTextUrl: knowledgeBaseFilePreviewTextPath(
        kbRef,
        selectedFile.name,
      ),
      size: selectedFile.size,
      id: `${kbRef}/${selectedFile.name}:${fileRevision}`,
    };
  }, [kbRef, selectedFile, fileRevision]);
  const toggleFileList = () => {
    if (isMobile) setMobileView(view => view === "files" ? "preview" : "files");
    else fileListPanel.toggle();
  };

  return (
    <div data-mobile-view={mobileView} className="dt-kb-files flex h-full min-h-0 min-w-0">
      <div className="dt-kb-file-list h-full shrink-0">
      <KbDocumentList
        kbName={kbRef}
        refreshKey={refreshKey + fileRevision}
        selectedFile={selectedFile?.name ?? null}
        onSelect={file => { setSelectedFile(file); if (file) setMobileView("preview"); }}
        collapsed={isMobile ? false : fileListPanel.collapsed}
        onToggleCollapsed={toggleFileList}
      />
      </div>
      <div className="dt-kb-preview flex min-h-0 min-w-0 flex-1 flex-col">
        {selectedFile && !kbUsesSelectedReading(kb) && <KbVisualCoverage key={`${kbRef}/${selectedFile.name}`} kbName={kbRef} sourcePath={selectedFile.name} revision={refreshKey + fileRevision} />}
        <KbFilePreview
          key={`${kbRef}:${fileRevision}`}
          source={previewSource}
          fileListCollapsed={isMobile ? true : fileListPanel.collapsed}
          onToggleFileList={toggleFileList}
        />
      </div>
    </div>
  );
}
