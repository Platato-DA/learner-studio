'use client'

import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { MessageSquare, Wrench } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import dynamic from 'next/dynamic'
import { activeWorkspaceId } from '@/lib/workspace-scope'
import { flushConversationDraft, studioConversationHref } from '@/lib/studio-conversation'
import { notify } from '@/lib/notifications'
import { WorkbenchEntry } from './reasoning/WorkbenchEntry'
import type { CaseId } from './launch/entry-copy'
import { CanvasHome } from './canvas/CanvasHome'
import { AskPortContext } from './canvas/LearnerCommandBar'
import type { AskPort } from '@/lib/workbench-entry'
import { useAccountEpoch } from './shared'

const StudioConversation = dynamic(() => import('@/features/chat/components/ChatWorkspace'), { ssr: false })
const desktop = '(min-width: 1280px)'

function listenWidth(change: () => void) {
  window.addEventListener('resize', change)
  return () => window.removeEventListener('resize', change)
}

function StudioDesk({ scope }: { scope: string }) {
  const { i18n } = useTranslation()
  const query = useSearchParams()
  const sessionId = query.get('conversation')
  const studyScope = query.get('scope') || undefined
  const card = query.get('card')
  const wide = useSyncExternalStore(listenWidth, () => window.matchMedia(desktop).matches, () => false)
  const spread = useSyncExternalStore(listenWidth, () => window.innerWidth >= 1160 && window.innerHeight >= 590, () => false)
  const [lab, setLab] = useState<CaseId | null>(null)
  const [panel, setPanel] = useState<'idle' | 'active' | 'closed'>('idle')
  const open = panel !== 'closed'
  // A visible, untouched sidebar still lets the canvas prepare its own question.
  const active = panel === 'active' || sessionId || studyScope || card || query.get('tools') || query.get('draft') || query.get('course') || query.get('task')
  const activate = () => setPanel('active')
  const [askPort, setAskPort] = useState<AskPort | null>(null)
  const opener = useRef<HTMLButtonElement>(null)
  const restoreFocus = useRef(false)
  useEffect(() => {
    if (!open && restoreFocus.current) {
      restoreFocus.current = false
      opener.current?.focus()
    }
  }, [open])
  const close = async () => {
    try {
      await flushConversationDraft()
      restoreFocus.current = true
      setPanel('closed')
    } catch {
      notify(i18n.language.startsWith('zh') ? '草稿保存失败，请重试。' : 'Could not save the draft. Try again.', { tone: 'error' })
    }
  }
  const chatLabel = i18n.language.startsWith('zh') ? '学习对话' : 'Study conversation'
  return (
    <main className="flex h-full min-h-0 min-w-0 overflow-hidden">
      {/* Even a sub-millisecond transition keeps the old camera transform for one frame on resize. */}
      <div className="relative min-w-0 flex-1 motion-reduce:[&_[data-mode=scatter]_*]:!transition-none">
        {wide && !open && (
          <div className="absolute right-4 top-3 z-20 flex">
          <button ref={opener} type="button" onClick={activate}
            className="inline-flex min-h-10 items-center gap-2 rounded-l-xl border border-r-0 border-[var(--studio-border)] bg-[var(--studio-surface)] px-3 text-sm shadow-sm">
            <MessageSquare size={16} aria-hidden />{chatLabel}
          </button>
          <Link prefetch={false} href={studioConversationHref({ workspace: scope, scope: studyScope, sessionId, card, embedded: true }) + '&tools=1'}
            onClick={activate} aria-label={i18n.language.startsWith('zh') ? '学习工具' : 'Study tools'}
            className="inline-flex min-h-10 items-center rounded-r-xl border border-[var(--studio-border)] bg-[var(--studio-surface)] px-2.5 text-sm shadow-sm">
            <Wrench size={14} aria-hidden />
          </Link>
          </div>
        )}
        <AskPortContext.Provider value={wide && open && active ? askPort : undefined}>
          <CanvasHome onLaunch={setLab} scope={scope} wide={wide} defaultScatter={spread} onAsk={activate} />
        </AskPortContext.Provider>
        {!wide && (
          <Link prefetch={false} href={studioConversationHref({ workspace: scope, scope: studyScope, sessionId, card })}
            className="hidden min-h-10 items-center gap-2 px-3 text-sm min-[951px]:absolute min-[951px]:right-4 min-[951px]:top-3 min-[951px]:z-20 min-[951px]:inline-flex min-[951px]:rounded-xl min-[951px]:border min-[951px]:border-[var(--studio-border)] min-[951px]:bg-[var(--studio-surface)]">
            <MessageSquare size={16} aria-hidden />{chatLabel}
          </Link>
        )}
      </div>
      {wide && open && (
        <aside aria-label={chatLabel} onFocusCapture={activate}
          className="relative z-20 w-[clamp(340px,27vw,400px)] min-w-0 shrink-0 border-l border-[var(--studio-border)] bg-[var(--studio-surface)]">
          <StudioConversation embedded onAskPort={setAskPort} onClose={() => void close()} />
        </aside>
      )}
      {lab && <WorkbenchEntry target={{ kind: 'pack', id: lab, rev: 1 }} onClose={() => setLab(null)} />}
    </main>
  )
}

export function StudioHome() {
  const scope = activeWorkspaceId()
  const accountEpoch = useAccountEpoch()
  return <StudioDesk key={JSON.stringify([accountEpoch, scope])} scope={scope} />
}
