import { beforeAll, describe, expect, it } from 'vitest'

import { checklistElementText } from '@/features/writing-workbench/checklist-element'
import { ensureLanguage, initI18n } from '@/i18n/init'

const i18n = initI18n('zh')

beforeAll(async () => {
  await ensureLanguage('zh')
  await i18n.changeLanguage('zh')
})

describe('writing checklist element labels', () => {
  it('uses natural Chinese labels for every preset element key', () => {
    const keys = [
      'original_journal_page_numbers',
      'standards',
      'data_checks',
      'current_statute_version',
      'original_judgment_case_number',
      'original_judgment_court',
      'original_judgment_presiding_judge',
      'original_judgment_key_numbers',
      'original_judgment_verbatim_wording',
      'case_facts',
      'literature_claims',
    ]
    const translate = (key: string, values?: Record<string, unknown>) => i18n.t(key, values)

    expect(checklistElementText(translate, 'original_journal_page_numbers')).toBe('原刊页码')
    expect(checklistElementText(translate, 'standards')).toBe('标准版本与条款')
    expect(checklistElementText(translate, 'data_checks')).toBe('数据表、单位与计算核验')
    for (const key of keys) {
      expect(checklistElementText(translate, key)).not.toContain('_')
    }
  })
})
