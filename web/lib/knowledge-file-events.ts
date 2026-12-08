/** Successful file writes also complete without an indexing task or socket. */
const EVENT_NAME = "knowledge:files-changed";
const revisions = new Map<string, number>();
export interface KnowledgeFileChange { kbRef: string; revision: number }

export function knowledgeFileRevision(kbRef: string): number {
  return revisions.get(kbRef) ?? 0;
}

export function notifyKnowledgeFilesChanged(kbRef: string): void {
  if (typeof window === "undefined") return;
  const revision = knowledgeFileRevision(kbRef) + 1;
  revisions.set(kbRef, revision);
  window.dispatchEvent(new CustomEvent<KnowledgeFileChange>(EVENT_NAME, { detail: { kbRef, revision } }));
}

export function subscribeKnowledgeFileChanges(listener: (change: KnowledgeFileChange) => void): () => void {
  if (typeof window === "undefined") return () => {};
  const handler = (event: Event) => listener((event as CustomEvent<KnowledgeFileChange>).detail);
  window.addEventListener(EVENT_NAME, handler);
  return () => window.removeEventListener(EVENT_NAME, handler);
}
