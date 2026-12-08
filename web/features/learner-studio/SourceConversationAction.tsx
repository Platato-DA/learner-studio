'use client'

import { useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { notify } from '@/lib/notifications'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { courseScope, recentStudySessions, studioConversationHref, studioDraftSlot, studySessionScope } from '@/lib/studio-conversation'
import { saveWorkspaceDraft } from '@/lib/workspace-drafts'
import { activeWorkspaceId } from '@/lib/workspace-scope'
import { secondaryClass } from './shared'
import { useSpaceCopy } from './space-copy'

export function SourceConversationAction({ courseId, workspace, prompt, label, returnTo, mode, card }: {
  courseId: string; workspace: string; prompt: string; label: string;
  returnTo?: string; mode?: string; card?: string;
}) {
  const router = useRouter()
  const { copy } = useSpaceCopy()
  const inFlight = useRef(false)
  const [busy, setBusy] = useState(false)

  async function open() {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    const epoch = recoveryPrincipalEpoch()
    const scope = courseScope(courseId)
    const assertCurrent = () => {
      if (activeWorkspaceId() !== workspace || recoveryPrincipalEpoch() !== epoch) {
        throw new DOMException('The conversation scope changed', 'AbortError')
      }
    }
    try {
      const recent = mode ? null : (await recentStudySessions(workspace, true).catch(() => []))
        .find(row => studySessionScope(row) === scope)
      assertCurrent()
      await saveWorkspaceDraft({ text: prompt, attachments: [] }, workspace, studioDraftSlot(scope, card), { append: !card, seed: Boolean(card), assertCurrent })
      assertCurrent()
      const href = studioConversationHref({ workspace, scope, sessionId: recent?.session_id, card, returnTo })
      router.push(mode ? `${href}&capability=${encodeURIComponent(mode)}` : href)
    } catch {
      notify(copy('暂时无法带草稿打开对话，请重试。', 'Could not open the conversation with a draft. Try again.'), { tone: 'error' })
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  return <button className={secondaryClass} type="button" disabled={busy} onClick={() => void open()}>{label}</button>
}
