'use client'

import { useRouter } from 'next/navigation'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { setPendingPrompt } from '@/lib/pending-prompt'

/**
 * The first thing a student can do on the landing screen: type a question.
 *
 * The question is handed to the chat composer rather than sent from here — the
 * chat owns course binding, capability choice and the evidence contract, and a
 * second send path would have to duplicate all three. The student still reads
 * the message before it goes out.
 */
export function TodayQuickAsk() {
  const { t } = useTranslation()
  const router = useRouter()
  const [question, setQuestion] = useState('')

  return <form
    className="flex min-w-0 items-center gap-2"
    onSubmit={event => {
      event.preventDefault()
      const text = question.trim()
      if (!text) return
      setPendingPrompt(text, 'chat')
      router.push('/chat')
    }}
  >
    <input
      value={question}
      onChange={event => setQuestion(event.target.value)}
      placeholder={t('Ask about your courseware')}
      aria-label={t('Ask about your courseware')}
      enterKeyHint="send"
      className="min-h-11 min-w-0 flex-1 rounded-xl border border-[var(--border)] bg-[var(--card)] px-3.5 text-sm outline-none transition-colors focus:border-[var(--foreground)]/30"
    />
    <button
      type="submit"
      disabled={!question.trim()}
      className="min-h-11 shrink-0 rounded-xl bg-[var(--foreground)] px-4 text-sm font-medium text-[var(--background)] transition-opacity disabled:opacity-40"
    >
      {t('Ask')}
    </button>
  </form>
}
