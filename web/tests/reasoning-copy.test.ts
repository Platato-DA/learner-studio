import assert from 'node:assert/strict'
import test from 'node:test'
import type { LabArtifact } from '../lib/reasoning-labs-api'
import { groups, packs } from '../lib/reasoning-packs'
import { entryCopy } from '../features/learner-studio/launch/entry-copy'
import { railCopy } from '../features/learner-studio/launch/rail-copy'
import { labCopy, labDraft } from '../features/learner-studio/reasoning/copy'

for (const [name, copy] of Object.entries({ entryCopy, railCopy, labCopy })) {
  test(name + ' has symmetric non-empty translations and matching placeholders', () => {
    assert.deepEqual(Object.keys(copy.en).sort(), Object.keys(copy.zh).sort())
    for (const [key, english] of Object.entries(copy.en)) {
      const chinese = (copy.zh as Record<string, string>)[key]
      assert.doesNotMatch(english, /\p{Script=Han}/u, key)
      assert.ok(english.trim() && chinese.trim(), key)
      assert.deepEqual(chinese.match(/\{\w+\}/g)?.sort(), english.match(/\{\w+\}/g)?.sort(), key)
    }
  })
}

test('entry, decision, slider, table and blank have accessible labels in both languages', () => {
  for (const language of ['zh', 'en'] as const) {
    const { mode, launch, prompt } = entryCopy[language]
    const { workbench, quiz } = railCopy[language]
    const { decisions, stage, route, books, matrix, blank, predict, revise, drawer } = labCopy[language]
    for (const label of [mode, launch, prompt, workbench, quiz, decisions, stage, route, books, matrix, blank, predict, revise, drawer]) {
      assert.match(label, language === 'zh' ? /\p{Script=Han}/u : /[A-Za-z]/)
    }
  }
})

test('all 13 reviewed packs have one menu entry and bilingual labels for every rule', () => {
  const ids = Object.values(groups).flat()
  assert.equal(ids.length, 13)
  assert.deepEqual([...ids].sort(), Object.keys(packs).sort())
  for (const id of ids) {
    for (const language of ['zh', 'en'] as const) {
      assert.ok(entryCopy[language][id])
      for (const method of [...packs[id].changes, ...packs[id].rules]) assert.ok(labCopy[language][method])
    }
  }
})

test('unrevealed drafts include the hash and precision operands without an answer', () => {
  const question = {
    prompt: '…', binding_ref: 'private', rule_ref: null,
    state: 'await_prediction' as const, allowed: ['predict', 'reveal'],
  }
  const cases: [LabArtifact, string[]][] = [
    [{ ...question, kind: 'birthday', change: 'add_keys',
      view: { kind: 'birthday', buckets: 32, itemsAfter: 7 } }, ['32', '2 → 7']],
    [{ ...question, kind: 'precision', change: 'increase_big',
      view: { kind: 'precision', small: 1, bigBefore: 100, bigAfter: 10000, precisionDigits: 4 } },
    ['A = 100 → 10000', 'B = 1']],
  ]
  for (const language of ['zh', 'en'] as const) {
    const t = labCopy[language]
    for (const [a, operands] of cases) {
      const text = labDraft(a, t, '…', '')
      for (const item of operands) assert.ok(text.includes(item))
      for (const hidden of ['private', t.reference, t.candidate]) assert.ok(!text.includes(hidden))
    }
  }
})
