import { render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { LibraryQuiz } from '@/features/study-desk/LibraryQuiz'
import type { Quiz, QuizAttempt } from '@/features/study-desk/output-api'

const fixture = vi.hoisted(() => ({ locale: 'en' }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: fixture.locale, resolvedLanguage: fixture.locale },
  }),
}))
vi.mock('@/context/AppShellContext', () => ({
  useAppShell: () => ({ language: fixture.locale.startsWith('zh') ? 'zh' : 'en' }),
}))

const quiz: Quiz = {
  id: 'quiz-booleans',
  status: 'ready',
  items: [
    {
      item_id: 'true-item',
      kind: 'truefalse',
      prompt: 'The first statement is true.',
      answer: 'True',
      explanation: '',
    },
    {
      item_id: 'false-item',
      kind: 'truefalse',
      prompt: 'The second statement is false.',
      answer: 'false',
      explanation: '',
    },
  ],
}

const attempt: QuizAttempt = {
  id: 'attempt-booleans',
  submitted_at: 1,
  redo_items: [],
  states: { correct: 2, incorrect: 0, needs_review: 0 },
  answers: [
    { item_id: 'true-item', response: 'true', verdict: 'correct' },
    { item_id: 'false-item', response: 'False', verdict: 'correct' },
  ],
}

function renderQuiz() {
  return render(<LibraryQuiz quiz={quiz} initialAttempts={[attempt]} library="course:statistics"
    workspace="study" deviceKey={`quiz-${fixture.locale}`} openCitation={() => {}} />)
}

function resultRow(prompt: string) {
  const row = screen.getByText(prompt).closest('li')
  expect(row).not.toBeNull()
  return row as HTMLElement
}

afterEach(() => {
  fixture.locale = 'en'
})

it('localizes true and false quiz results in English', () => {
  fixture.locale = 'en'
  renderQuiz()

  const truth = resultRow(quiz.items[0].prompt)
  expect(truth).toHaveTextContent('Your answer · True')
  expect(truth).toHaveTextContent('Answer · True')
  expect(truth).not.toHaveTextContent('Your answer · true')

  const falsehood = resultRow(quiz.items[1].prompt)
  expect(falsehood).toHaveTextContent('Your answer · False')
  expect(falsehood).toHaveTextContent('Answer · False')
  expect(falsehood).not.toHaveTextContent('Answer · false')
})

it('localizes true and false quiz results in Chinese', () => {
  fixture.locale = 'zh-CN'
  renderQuiz()

  const truth = resultRow(quiz.items[0].prompt)
  expect(truth).toHaveTextContent('你的答案 · 正确')
  expect(truth).toHaveTextContent('答案 · 正确')
  expect(truth).not.toHaveTextContent('你的答案 · true')
  expect(truth).not.toHaveTextContent('答案 · True')

  const falsehood = resultRow(quiz.items[1].prompt)
  expect(falsehood).toHaveTextContent('你的答案 · 错误')
  expect(falsehood).toHaveTextContent('答案 · 错误')
  expect(falsehood).not.toHaveTextContent('你的答案 · False')
  expect(falsehood).not.toHaveTextContent('答案 · false')
})
