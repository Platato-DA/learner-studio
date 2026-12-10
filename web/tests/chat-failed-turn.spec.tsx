import { render, screen } from '@testing-library/react'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { ChatMessageList } from '@/features/chat/messages'
import type { StreamEvent } from '@/features/chat/model/protocol'
import { ensureLanguage, initI18n } from '@/i18n/init'

const i18n = initI18n('zh')

beforeAll(async () => {
  await ensureLanguage('zh')
  await i18n.changeLanguage('zh')
})

describe('失败的聊天轮次', () => {
  it('历史重载后绝不显示已完成，而显示失败态并提供重试入口', () => {
    // C-FAILURE-720 evidence: a failed turn reloaded from the archive showed
    // 「已完成」 next to 「这次回答未能生成，请重试。」 — the trace summary
    // read only cancellation, so failure fell through to the responded label.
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
        type: 'error',
        source: 'chat',
        stage: '',
        content: 'Provider quota exceeded',
        metadata: { turn_terminal: true, status: 'failed', error_code: 'llm_error', retryable: true },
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
        onRegenerateMessage={vi.fn()}
      />,
    )

    expect(screen.queryByText('已完成')).toBeNull()
    expect(screen.getAllByText('回答未完成').length).toBeGreaterThan(0)
  })

  it('完成的轮次仍显示已完成，不受失败判定影响', () => {
    const events = [
      {
        type: 'content',
        source: 'chat',
        stage: 'responding',
        content: '这是完整回答。',
        metadata: { call_id: 'round-1', call_kind: 'agent_loop_round' },
        timestamp: 10,
      },
      {
        type: 'done',
        source: 'turn_runtime',
        stage: '',
        content: '',
        metadata: { status: 'completed' },
        turn_id: 'turn-1',
        timestamp: 12,
      },
    ] as StreamEvent[]

    render(
      <ChatMessageList
        messages={[
          { id: 1, role: 'user', content: '请解释这个概念', parentMessageId: null },
          { id: 2, role: 'assistant', content: '这是完整回答。', parentMessageId: 1, events },
        ]}
        isStreaming={false}
        onCopyAssistantMessage={vi.fn()}
        onRegenerateMessage={vi.fn()}
      />,
    )

    expect(screen.queryByText('回答未完成')).toBeNull()
  })
})
