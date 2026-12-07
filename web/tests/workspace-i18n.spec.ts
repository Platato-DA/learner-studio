// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { expect, it } from 'vitest'
import { ensureLanguage, initI18n } from '@/i18n/init'
import common from '@/locales/zh/common.json'

it('loads all workspace resource translations in the runtime namespace', async () => {
  const i18n = initI18n()
  await ensureLanguage('zh')
  const t = i18n.getFixedT('zh', 'app')
  for (const key of Object.keys(common).filter(key => !key.startsWith('language.') && !key.startsWith('common.'))) {
    expect(i18n.exists(key, { lng: 'zh', ns: 'app' }), key).toBe(true)
  }
  expect(t('Automatic installation is unavailable in this learner studio release.')).toBe('此版本的 Learner Studio 不支持自动安装更新。')
  const emptySelection = 'None selected. This resource type is unavailable in this workspace.'
  expect(t(emptySelection)).toBe(common[emptySelection])
  expect(t(emptySelection)).toBe('尚未选择，此工作区将无法使用这类资源。')
  expect(t('Assigned resources')).toBe('分配资源')
  expect(t('MCP services')).toBe('MCP 服务')
  expect(t('Workspace instructions')).toBe('工作区提示词')
  expect(t('Clear instructions')).toBe('清空提示词')
  expect(t('contextBudget.segment.workspace_instructions')).toBe('工作区提示词')
  expect(t('{{count}} resources selected', { count: 2 })).toBe('已选择 2 项资源')
})
