import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { ChatMessageList } from '@/features/chat/messages'
import type { StreamEvent } from '@/features/chat/model/protocol'
import { ensureLanguage, initI18n } from '@/i18n/init'

const i18n = initI18n('zh')

beforeAll(async () => {
  await ensureLanguage('zh')
  await i18n.changeLanguage('zh')
})

describe('已停止的聊天轮次', () => {
  it('历史重载后固定显示已停止，并提供重新生成入口', async () => {
    const regenerate = vi.fn()
    const events = [
      {
        type: 'thinking',
        source: 'chat',
        stage: 'responding',
        content: 'checking the evidence',
        metadata: { call_id: 'round-1', call_kind: 'agent_loop_round' },
        timestamp: 10,
      },
      {
        type: 'done',
        source: 'turn_runtime',
        stage: '',
        content: '',
        metadata: { status: 'cancelled', synthesized: true },
        turn_id: 'turn-1',
        timestamp: 12,
      },
    ] as StreamEvent[]

    render(
      <ChatMessageList
        messages={[
          { id: 1, role: 'user', content: '请解释这个概念', parentMessageId: null },
          { id: 2, role: 'assistant', content: '', parentMessageId: 1, events },
        ]}
        isStreaming={false}
        onCopyAssistantMessage={vi.fn()}
        onRegenerateMessage={regenerate}
      />,
    )

    expect(screen.queryByText('已完成')).toBeNull()
    expect(screen.getAllByText('已停止').length).toBeGreaterThan(0)
    const retry = screen.getByRole('button', { name: '重新生成' })
    await userEvent.setup().click(retry)
    expect(regenerate).toHaveBeenCalledOnce()
  })
})
