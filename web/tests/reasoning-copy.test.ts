import assert from 'node:assert/strict'
import test from 'node:test'
import { entryCopy } from '../features/learner-studio/launch/entry-copy'
import { railCopy } from '../features/learner-studio/launch/rail-copy'
import { labCopy } from '../features/learner-studio/reasoning/copy'

for (const [name, copy] of Object.entries({ entryCopy, railCopy, labCopy })) {
  test(name + ' has symmetric non-empty translations and matching placeholders', () => {
    assert.deepEqual(Object.keys(copy.en).sort(), Object.keys(copy.zh).sort())
    for (const [key, english] of Object.entries(copy.en)) {
      const chinese = (copy.zh as Record<string, string>)[key]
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
