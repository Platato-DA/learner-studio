'use client'

import { useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { ApiError } from '@/shared/api/errors'
import { notify } from '@/lib/notifications'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { courseScope, recentStudySessions, studioConversationHref, studioDraftSlot, studySessionScope } from '@/lib/studio-conversation'
import { saveWorkspaceDraft, type CoursePageAttachment } from '@/lib/workspace-drafts'
import { activeWorkspaceId } from '@/lib/workspace-scope'
import { secondaryClass } from './shared'
import { useSpaceCopy } from './space-copy'

export function SourceConversationAction({ courseId, workspace, prompt, label, returnTo, mode, card, pageImage }: {
  courseId: string; workspace: string; prompt: string; label: string;
  returnTo?: string; mode?: string; card?: string;
  pageImage?: () => Promise<CoursePageAttachment>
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
      const image = pageImage ? await pageImage() : undefined
      assertCurrent()
      if (image && image.source.courseId !== courseId) throw new Error('The page belongs to another course.')
      const attachments = image ? [image] : []
      await saveWorkspaceDraft({ text: prompt, attachments }, workspace, studioDraftSlot(scope, card), { append: !card, seed: Boolean(card), assertCurrent })
      assertCurrent()
      const href = studioConversationHref({ workspace, scope, sessionId: recent?.session_id, card, returnTo })
      router.push(mode ? `${href}&capability=${encodeURIComponent(mode)}` : href)
    } catch (error) {
      if (pageImage && error instanceof ApiError && error.status === 409) {
        notify(copy('文件已更新，请刷新并查看当前原件后重试。', 'The file changed. Refresh and check the current original before trying again.'), { tone: 'error' })
        return
      }
      const message = pageImage
        ? copy('无法添加本页画面，请检查原件后重试。', 'Could not attach this page. Check the original and try again.')
        : copy('暂时无法带草稿打开对话，请重试。', 'Could not open the conversation with a draft. Try again.')
      notify(message, { tone: 'error' })
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  return <button className={secondaryClass} type="button" disabled={busy} onClick={() => void open()}>
    {busy && pageImage ? copy('正在准备画面…', 'Preparing image…') : label}
  </button>
}
