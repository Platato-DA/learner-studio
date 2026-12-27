'use client'

import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useCapabilityAccess } from '@/components/access/CapabilityAccessContext'
import AnswerEvidenceMarkdown from '@/components/common/AnswerEvidenceMarkdown'
import { useAppShell } from '@/context/AppShellContext'
import { useOnlineStatus } from "@/hooks/useOnlineStatus"
import { useChatStateAdapter } from '@/features/chat/ChatStateAdapter'
import type { StreamEvent } from '@/features/chat/model/protocol'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { useImeComposing } from "@/lib/use-ime-composing"
import { shouldSubmitOnEnter } from '@/lib/composer-keyboard'
import { buildVisiblePath } from '@/lib/message-branches'
import { readWorkspaceDraft, saveWorkspaceDraft } from '@/lib/workspace-drafts'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { knowledgeBaseRoute } from '@/lib/resource-routes'
import { deskDraftSlot, positiveParam } from '@/lib/workbench-routes'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { type LibraryCitation, type LibrarySource } from './api'
import { OutputActions } from './OutputActions'
import { studyOutcome } from '@/lib/chat-outcome'
import { labelAnswerSegments, readAnswerSegments } from '@/lib/course-citations'
import { StudyRecoveryActions } from './StudyRecoveryActions'
import { citationMarkdown } from './output-markdown'
import { readDeskState, writeDeskState } from './state'

export function libraryAnswer(events: StreamEvent[] | undefined, library: string) {
  const result = events?.findLast(event => event.type === 'result' && event.metadata?.library_id === library)
  const metadata = result?.metadata
  const published = result ? metadata?.answer_segments : events?.findLast(event =>
    event.type === 'content' && event.source === 'study_library' && event.metadata?.library_id === library && Array.isArray(event.metadata.answer_segments)
  )?.metadata?.answer_segments
  return {
    status: metadata?.status,
    interpreted: Number(metadata?.interpretations ?? 0) > 0,
    segments: readAnswerSegments(published),
    citations: (Array.isArray(metadata?.citations) ? metadata.citations : []) as LibraryCitation[],
    web: (metadata?.web as { status?: string } | undefined)?.status,
    gaps: (Array.isArray(metadata?.gaps) ? metadata.gaps : []) as string[],
  }
}

export function useDeskSession(library: string, workspace: string, session: string, binding: 'course' | 'study_library') {
  const { state, loadSession } = useChatStateAdapter()
  const { setActiveSessionId } = useAppShell()
  const [ready, setReady] = useState(false)
  const [slow, setSlow] = useState(false)
  const [loadError, setLoadError] = useState(false)
  const [retry, setRetry] = useState(0)
  const active = state.sessionId === session && (state.workspaceId || '') === workspace &&
    (binding === 'study_library' ? !state.courseId : 'course:' + state.courseId === library)
  useEffect(() => {
    const controller = new AbortController()
    const epoch = recoveryPrincipalEpoch()
    const current = () => !controller.signal.aborted && epoch === recoveryPrincipalEpoch() && activeWorkspaceId() === workspace
    const timer = window.setTimeout(() => setSlow(true), 5000)
    void loadSession(session, { signal: controller.signal, expected: { library, workspace, binding } })
      .then(messages => {
        if (!current()) return
        if (!messages) { setLoadError(true); return }
        setActiveSessionId(session)
        setReady(true)
      })
      .catch(() => { if (current()) setLoadError(true) })
      .finally(() => clearTimeout(timer))
    return () => { controller.abort(); clearTimeout(timer) }
  }, [binding, library, loadSession, retry, session, setActiveSessionId, workspace])
  function retryLoad() {
    setReady(false)
    setSlow(false)
    setLoadError(false)
    setRetry(value => value + 1)
  }
  return { ready, active, slow, loadError, retryLoad }
}

export function LibraryConversation({ library, session, workspace, deviceKey, selected, refreshing, openCitation, onSave, prompt, onPromptHandled, onSources }: {
  library: string
  session: string
  workspace: string
  deviceKey: string
  selected: LibrarySource[]
  refreshing: boolean
  openCitation: (citation: LibraryCitation) => void
  onSave: (messageId: number) => void
  onSources?: () => void
  prompt?: { text: string }
  onPromptHandled?: () => void
}) {
  const { copy } = useSpaceCopy()
  const online = useOnlineStatus()
  const { isComposingRef, onCompositionStart, onCompositionEnd } = useImeComposing()
  const { has } = useCapabilityAccess()
  const { ready, active, slow, loadError, retryLoad } = useDeskSession(library, workspace, session, 'study_library')
  const search = useSearchParams()
  const { state, sendMessage, cancelStreamingTurn, retryFailedSubmission, resendLastMessage } = useChatStateAdapter()
  const [draftError, setDraftError] = useState(false)
  const [draftReady, setDraftReady] = useState(false)
  const [draft, setDraft] = useState('')
  const [web, setWeb] = useState(false)
  const [sending, setSending] = useState(false)
  const busy = active && (state.isStreaming || sending)
  const draftSlot = deskDraftSlot(library, session, search.get('draft'))
  const [incompatible, setIncompatible] = useState(false)
  const scrollKey = `${deviceKey}:scroll:${session}`
  const root = useRef<HTMLDivElement>(null)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const keepAtEnd = useRef(false)
  const scrollReady = useRef(false)
  const openedCitation = useRef('')
  const sendingNow = useRef(false)
  const draftWrites = useRef(Promise.resolve())
  const [initialPosition] = useState(() => readDeskState(scrollKey, -1))

  useEffect(() => {
    let active = true
    setDraftReady(false)
    void readWorkspaceDraft(workspace, draftSlot)
      .then(saved => {
        if (!active) return
        setIncompatible(Boolean(saved?.attachments.length))
        setDraft(saved?.text ?? '')
      })
      .catch(() => { if (active) setDraftError(true) })
      .finally(() => { if (active) setDraftReady(true) })
    return () => { active = false }
  }, [draftSlot, workspace])

  useEffect(() => {
    const flush = (event: Event) => {
      const pending = draftWrites.current.then(async () => {
        if (!textarea.current?.value || !navigator.storage?.estimate) return
        // Browsers can acknowledge a small IndexedDB write from reserved space
        // even after the origin has exceeded its quota. Keep the editor open.
        const space = await navigator.storage.estimate().catch(() => undefined)
        if (space?.quota !== undefined && space.usage !== undefined && space.usage > space.quota)
          throw new DOMException('Draft storage full', 'QuotaExceededError')
      })
      const writes = (event as CustomEvent<Promise<void>[]>).detail
      writes.push(pending)
    }
    window.addEventListener('deeptutor:before-workspace-switch', flush)
    return () => window.removeEventListener('deeptutor:before-workspace-switch', flush)
  }, [])

  function changeDraft(text: string) {
    setDraft(text)
    const epoch = recoveryPrincipalEpoch()
    draftWrites.current = draftWrites.current.catch(() => undefined).then(() =>
      saveWorkspaceDraft({ text, attachments: [] }, workspace, draftSlot, {
        assertCurrent: () => {
          if (recoveryPrincipalEpoch() !== epoch) throw new DOMException('The account changed', 'AbortError')
        },
      }),
    )
    void draftWrites.current.then(() => setDraftError(false), () => setDraftError(true))
  }

  const seenPrompt = useRef<typeof prompt>(undefined)
  useEffect(() => {
    if (!active || !ready || !draftReady || draftError || incompatible || !prompt || seenPrompt.current === prompt || draft.trim()) return
    seenPrompt.current = prompt
    changeDraft(prompt.text)
    onPromptHandled?.()
    textarea.current?.focus()
    // The prompt is handled once. Editing the draft must not append it again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, ready, draftReady, draftError, incompatible, prompt])

  useLayoutEffect(() => {
    const node = root.current
    if (!node || !ready || !active || !node.clientHeight) return
    if (!scrollReady.current) {
      node.scrollTop = initialPosition < 0 ? node.scrollHeight : initialPosition
      keepAtEnd.current = node.scrollHeight - node.scrollTop - node.clientHeight < 48
      scrollReady.current = true
    } else if (keepAtEnd.current) node.scrollTop = node.scrollHeight
  }, [active, initialPosition, ready, state.messages, busy])

  useEffect(() => {
    const node = root.current
    if (!node || !ready || !active || scrollReady.current) return
    const observer = new ResizeObserver(() => {
      if (!node.clientHeight || scrollReady.current) return
      node.scrollTop = initialPosition < 0 ? node.scrollHeight : initialPosition
      keepAtEnd.current = node.scrollHeight - node.scrollTop - node.clientHeight < 48
      scrollReady.current = true
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [active, initialPosition, ready])

  const messages = active && ready ? buildVisiblePath(state.messages, state.selectedBranches).messages.filter(message => message.role !== 'system') : []
  const answerId = positiveParam(search, 'answer')
  const message = answerId && messages.find(row => row.id === answerId && row.role === 'assistant')
  const citationId = search.get('source')
  useEffect(() => {
    const key = `${answerId}:${citationId}`
    if (!message || openedCitation.current === key) return
    openedCitation.current = key
    root.current?.querySelector(`[data-answer="${answerId}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'instant' })
    if (citationId) {
      const citation = libraryAnswer(message.events, library).citations.find(row => row.id === citationId)
      if (citation) openCitation(citation)
    }
  }, [answerId, citationId, library, message, openCitation])

  async function send() {
    const question = draft.trim()
    if (!online || !question || !ready || !draftReady || !active || busy || sendingNow.current || refreshing) return
    sendingNow.current = true
    setSending(true)
    keepAtEnd.current = true
    try {
      const config = {
        select: selected.map(source => ({ key: source.key, ...(source.ref.version ? { version: source.ref.version } : {}) })),
        web,
      }
      const sent = await sendMessage(question, undefined, config, undefined, undefined, {
        capability: 'study_library', resolveOnAdmission: true,
      })
      if (sent) {
        changeDraft('')
        setWeb(false)
      }
    } finally {
      sendingNow.current = false
      setSending(false)
    }
  }

  const canEdit = ready && active && draftReady && !incompatible
  const modelSettings = !has('llm') && <Link href={scopedUrl('/settings/llm', workspace)} className="text-sm underline">{copy('模型设置', 'Model settings')}</Link>
  const lastMessage = messages.at(-1)
  const showFailedTurnRetry = ready && active && !busy && state.lastTurnFailed &&
    !(lastMessage?.role === 'assistant' && studyOutcome(lastMessage.events ?? [])) && !messages.some(message => message.failedSubmission)
  return <div className="flex min-h-0 flex-1 flex-col">
    <div ref={root} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-3 sm:px-6" onScroll={event => {
      const node = event.currentTarget
      if (!node.clientHeight || !scrollReady.current) return
      keepAtEnd.current = node.scrollHeight - node.scrollTop - node.clientHeight < 48
      writeDeskState(scrollKey, node.scrollTop)
    }}>
      <div className="mx-auto max-w-3xl space-y-5">
        {loadError ? <div role="alert" className="text-sm"><p>{copy('无法打开对话，请重试。', 'The conversation could not be opened. Try again.')}</p>
          <button className={secondaryClass} onClick={retryLoad}>{copy('重试', 'Try again')}</button>
        </div> : !ready || !active ? <div role="status">{copy('正在打开对话…', 'Opening conversation…')}
          {slow && <button type="button" className={secondaryClass} onClick={retryLoad}>{copy('重试', 'Try again')}</button>}
        </div> : null}
        {ready && active && search.has('answer') && !message && <p role="status" className="text-sm">
          {copy('这条回答在当前对话分支中不可用。', 'This answer is unavailable in the current branch.')}
        </p>}
        {messages.map((message, index) => {
          const answer = libraryAnswer(message.events, library)
          const assistant = message.role === 'assistant'
          const outcome = assistant ? studyOutcome(message.events ?? []) : null
          const messageId = message.id
          const evidenceLabels = {
            source: copy('原文摘录', 'Source excerpt'), model: copy('模型讲解', 'Model explanation'),
          }
          const labelled = assistant ? labelAnswerSegments(message.content, answer.segments, evidenceLabels) : message.content
          const displayContent = message.content.replace(/\[\[ev:(\d+)\]\]/g, '[$1]')
          const displaySegments = answer.segments.map(segment => ({
            ...segment,
            text: segment.text.replace(/\[\[ev:(\d+)\]\]/g, '[$1]'),
          }))
          return <article key={message.id} data-answer={message.id} className={assistant
            ? 'min-w-0 space-y-3 text-sm leading-7' : 'ml-auto w-fit max-w-[90%] whitespace-pre-wrap break-words rounded-xl bg-[var(--muted)] px-4 py-2 text-sm leading-7'}>
            {assistant && answer.interpreted && !answer.segments.length && <p className="text-xs font-medium text-[var(--muted-foreground)]">{copy('模型讲解', 'Model explanation')}</p>}
            {assistant ? <AnswerEvidenceMarkdown content={displayContent} segments={displaySegments} labels={evidenceLabels} /> : message.content}
            <div className="flex flex-wrap items-center gap-2 empty:hidden">
              {answer.citations.map((citation, index) =>
                <button key={citation.id || index} type="button" className={`${secondaryClass} max-w-full text-xs`}
                  onClick={() => openCitation(citation)}>
                  <span className="min-w-0 break-words text-left">{citation.id?.replace(/^ev/, '') || index + 1}. {citation.scope === 'web'
                    ? copy('网页补充', 'Web supplement') : citation.kind === 'web_link' ? copy('本库网页', 'Saved web page') : copy('本库资料', 'Library source')} · {citation.title}</span>
                </button>)}
              {assistant && message.content && !busy && <OutputActions title={copy('学习回答', 'Study answer')}
                record={{ kind: 'answer', body: message.content, citations: answer.citations, interpreted: answer.interpreted, answer_segments: answer.segments }}
                text={[labelled, ...answer.citations.map(citationMarkdown)].join('\n\n')} />}
              {assistant && answer.status === 'ok' && messageId !== undefined && messageId > 0 &&
                <button type="button" className={secondaryClass} onClick={() => onSave(messageId)}>
                  {copy('存为本库笔记', 'Save to library notes')}
                </button>}
            </div>
            {outcome && <StudyRecoveryActions outcome={outcome} course={library.startsWith('course:') ? library.slice(7) : undefined}
              question={messages[index - 1]?.role === 'user' ? messages[index - 1].content : ''} onSources={onSources}
              onRetry={message === lastMessage && !busy ? () => void resendLastMessage() : undefined} />}
            {answer.web === 'unavailable' && <p role="status">{copy('网页补充暂时不可用。', 'Web supplement is unavailable.')}</p>}
            {answer.gaps.includes('source_changed') && <p role="status">{copy('资料在查询期间有变化。可刷新资料后再问。', 'A source changed during the query. Refresh the sources and ask again.')}</p>}
            {answer.gaps.includes('kb_index_needs_refresh') && <div className="text-sm">
              {answer.status !== 'no_evidence' && <p role="status">{copy(
                '部分知识库索引需要更新。重新索引后可再次查询。',
                'Some knowledge base entries need re-indexing. You can ask again after re-indexing.',
              )}</p>}
              <Link className="underline" href={scopedUrl(knowledgeBaseRoute(library.startsWith('kb:') ? library.slice(3) : null), workspace)}
                target="_blank" rel="noreferrer">{copy('打开知识库', 'Open knowledge base')}</Link>
            </div>}
            {message.failedSubmission && messageId !== undefined && <button type="button" className={secondaryClass} disabled={busy} onClick={() => void retryFailedSubmission(messageId)}>{copy('重试发送', 'Retry sending')}</button>}
          </article>
        })}
        {busy && <p role="status" className="text-sm text-[var(--muted-foreground)]">{copy('正在查找资料并回答…', 'Checking sources and answering…')}</p>}
        {showFailedTurnRetry &&
          <div role="alert" className="flex flex-wrap items-center gap-2 text-sm"><span>{copy('这次问答未完成。', 'This answer did not finish.')}</span>
            <button type="button" className={secondaryClass} onClick={() => void resendLastMessage()}>{copy('重试问答', 'Retry question')}</button>
          </div>}
      </div>
    </div>
    {prompt && !canEdit && <div className="p-4 text-sm">
      {prompt.text} <button type="button" className={secondaryClass} onClick={onPromptHandled}>{copy('放弃问题', 'Dismiss question')}</button>
    </div>}
    {ready && active && incompatible && <p role="alert" className="p-4">
      {copy('本库对话不支持图片附件。原稿已保留，请返回原页。', 'Library chat cannot accept images. Your draft is saved. Return to the source page.')}
    </p>}
    {!canEdit && modelSettings && <div className="px-4 py-2">{modelSettings}</div>}
    {canEdit && <form className="shrink-0 border-t border-[var(--border)] bg-[var(--background)] px-4 py-3" onSubmit={event => { event.preventDefault(); void send() }}>
      <div className="mx-auto max-w-3xl space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-1 text-xs text-[var(--muted-foreground)]">
          <span aria-live="polite">{copy(`已选 ${selected.length} 项资料`, `${selected.length} sources selected`)}</span>
          <label className="inline-flex min-h-9 items-center gap-2"><input type="checkbox" checked={web} disabled={busy}
            className="accent-[var(--studio-accent)]" onChange={event => setWeb(event.target.checked)} />{copy('补充网页', 'Supplement with web')}</label>
        </div>
        {prompt && <div className="flex flex-wrap items-center gap-2 text-sm">
          <span>{prompt.text}</span>
          <button type="button" className={secondaryClass} disabled={sending || draft.length + prompt.text.length + 2 > 12000}
            onClick={() => {
              changeDraft([draft, prompt.text].filter(Boolean).join('\n\n'))
              onPromptHandled?.()
              textarea.current?.focus()
            }}>{copy('插入问题', 'Insert question')}</button>
          <button type="button" className={secondaryClass} onClick={onPromptHandled}>{copy('放弃问题', 'Dismiss question')}</button>
        </div>}
        <textarea ref={textarea} className={fieldClass} rows={2} maxLength={12000} value={draft}
          aria-label={copy('输入问题', 'Question')} placeholder={copy('问问这本资料库…', 'Ask this library…')}
          disabled={!ready || !active || !draftReady || sending} onChange={event => changeDraft(event.target.value)}
          onCompositionStart={onCompositionStart} onCompositionEnd={onCompositionEnd}
          onKeyDown={event => {
            if (shouldSubmitOnEnter(event, isComposingRef.current) && has('llm')) {
              event.preventDefault(); void send()
            }
          }} />
        <div className="flex flex-wrap items-center justify-end gap-2">
          {draftError && <span role="alert" className="text-xs text-[var(--destructive)]">{copy('草稿存储不可用。', 'Draft storage is unavailable.')}</span>}
          {modelSettings}
          {busy ? <button type="button" className={secondaryClass} disabled={!state.isStreaming} onClick={() => void cancelStreamingTurn()}>{copy('停止', 'Stop')}</button>
            : <button className={primaryClass} disabled={!online || !!loadError || !ready || !active || refreshing || !draft.trim() || !has('llm')}>{copy('发送', 'Send')}</button>}
        </div>
      </div>
    </form>}
  </div>
}
