import { beforeEach, expect, it } from 'vitest'
import { consumeLearnerTaskPrompt, stageLearnerTaskPrompt } from '@/tests/fixtures/legacy-task-prompt'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'

const account = (user_id: string) => ({ enabled: true, authenticated: true, user_id })

beforeEach(() => { sessionStorage.clear(); updateRecoveryPrincipal(null) })

it('hands the opening to exactly one matching task in its content workspace', () => {
  updateRecoveryPrincipal(account('a'))
  stageLearnerTaskPrompt('task-1', 'study', 'My private course draft')
  expect(consumeLearnerTaskPrompt('task-2', 'study')).toBe('')
  expect(consumeLearnerTaskPrompt('task-1', 'elsewhere')).toBe('')
  expect(consumeLearnerTaskPrompt('task-1', 'study')).toBe('My private course draft')
  expect(consumeLearnerTaskPrompt('task-1', 'study')).toBe('')
  expect(sessionStorage.getItem('deeptutor.pendingPrompt.chat')).toBeNull()
})

it('cannot expose the previous account opening to a different account', () => {
  updateRecoveryPrincipal(account('a'))
  stageLearnerTaskPrompt('task-1', '', 'Student A private work')
  updateRecoveryPrincipal(account('b'))
  expect(consumeLearnerTaskPrompt('task-1', '')).toBe('')
  stageLearnerTaskPrompt('task-1', '', 'Student B own work')
  expect(consumeLearnerTaskPrompt('task-1', '')).toBe('Student B own work')
})

it('does not revive an opening from an earlier login of the same account', () => {
  updateRecoveryPrincipal(account('a'))
  stageLearnerTaskPrompt('task-1', '', 'Old login private work')
  updateRecoveryPrincipal(null)
  updateRecoveryPrincipal(account('a'))
  expect(consumeLearnerTaskPrompt('task-1', '')).toBe('')
})

it('neither stages nor consumes private text before account verification', () => {
  stageLearnerTaskPrompt('task-1', '', 'Unowned text')
  expect(sessionStorage.length).toBe(0)
  expect(consumeLearnerTaskPrompt('task-1', '')).toBe('')
  updateRecoveryPrincipal(account('a'))
  stageLearnerTaskPrompt('task-1', '', 'Verified owner text')
  updateRecoveryPrincipal(null)
  expect(consumeLearnerTaskPrompt('task-1', '')).toBe('')
})

it('supports the verified local single-user identity without a login', () => {
  updateRecoveryPrincipal({ enabled: false, authenticated: false })
  stageLearnerTaskPrompt('task-local', '', 'Local study draft')
  expect(consumeLearnerTaskPrompt('task-local', '')).toBe('Local study draft')
})
