// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { Activity, Archive, BarChart3, Boxes, Settings2 } from 'lucide-react'
import {
  SETTINGS_CATEGORIES,
  isSettingsCategoryVisible,
  isSettingsLeafVisible,
  resolveSettingsKey,
  type Lang,
  type SettingsLeaf,
} from './settings-nav'
import { modelSetupV1Enabled } from '@/lib/model-setup-flag'
import type { SettingsAccess } from './settings-access'

export const MODEL_SETUP_PAGE: SettingsLeaf = {
  key: 'model-setup',
  label: { en: 'Models & connections', zh: '模型与连接' },
  blurb: { en: 'Current model and connection status', zh: '当前模型与连接状态' },
  icon: Boxes,
  href: '/settings/model-setup',
  tile: '',
}

export const MODEL_SETTINGS_GROUP = {
  key: 'models-connections',
  label: MODEL_SETUP_PAGE.label,
  keys: [
    MODEL_SETUP_PAGE.key,
    'connections',
    'llm',
    'task-models',
    'embedding',
    'search',
    'voice',
    'multimodal',
    'network',
  ],
}

export const SETTINGS_PAGE_GROUPS: { key: string; label: Lang; keys: string[] }[] = [
  MODEL_SETTINGS_GROUP,
  {
    key: 'learning-preferences',
    label: { en: 'Learning preferences', zh: '学习偏好' },
    keys: [
      'starters',
      'tools',
      'capabilities',
      'attachments',
      'learner-profile',
      'progress',
      'memory',
    ],
  },
  {
    key: 'data-privacy',
    label: { en: 'Data & privacy', zh: '数据与隐私' },
    keys: ['workspace', 'knowledge', 'data-migration', 'usage', 'archive'],
  },
  {
    key: 'appearance-language',
    label: { en: 'Appearance & language', zh: '外观与语言' },
    keys: ['general', 'appearance'],
  },
  {
    key: 'about',
    label: { en: 'About', zh: '关于' },
    keys: ['status', 'about'],
  },
]

/**
 * Pages laid out as master–detail (a list rail beside an editor). They need the
 * width for both columns: at the shared 960px cap the editor column came out
 * around 590px, so its fields sat in one cramped stack with hundreds of unused
 * pixels beside them. Text-only preference pages stay narrow on purpose.
 */
const WIDE_SETTINGS_PAGES = new Set([
  'connections',
  'llm',
  'embedding',
  'search',
  'voice',
  'multimodal',
])

export function isWideSettingsPage(key: string): boolean {
  return WIDE_SETTINGS_PAGES.has(resolveSettingsKey(key))
}

const extraPages: SettingsLeaf[] = [
  {
    key: 'data-migration',
    label: { en: 'Data & privacy', zh: '数据与隐私' },
    blurb: { en: 'Migrate, export or delete learning data', zh: '迁移、导出或删除学习数据' },
    icon: Archive,
    href: '/settings/data-migration',
    tile: '',
  },
  {
    key: 'usage',
    label: { en: 'Usage statistics', zh: '用量统计' },
    blurb: { en: 'Model usage and conversation activity', zh: '模型用量与对话活跃情况' },
    icon: BarChart3,
    href: '/settings/usage',
    tile: '',
  },
  {
    key: 'archive',
    label: { en: 'Archived chats', zh: '已归档的聊天' },
    blurb: {
      en: 'Search, unarchive, or permanently delete archived conversations',
      zh: '搜索、取消归档或永久删除已归档的对话',
    },
    icon: Archive,
    href: '/settings/archive',
    tile: '',
  },
  {
    key: 'general',
    label: { en: 'General', zh: '常规' },
    blurb: {
      en: 'Interface language, response language, and setup help',
      zh: '界面语言、回复语言与配置帮助',
    },
    icon: Settings2,
    href: '/settings/general',
    tile: '',
  },
  {
    key: 'status',
    label: { en: 'Runtime status', zh: '运行状态' },
    blurb: {
      en: 'Service readiness, diagnostics, and memory usage',
      zh: '服务就绪情况、诊断与内存占用',
    },
    icon: Activity,
    href: '/settings/status',
    tile: '',
  },
]

export function visibleSettingsPages(access: SettingsAccess): SettingsLeaf[] {
  return [
    ...(modelSetupV1Enabled() ? [MODEL_SETUP_PAGE] : []),
    ...extraPages,
    ...SETTINGS_CATEGORIES.filter(category => isSettingsCategoryVisible(category, access))
      .flatMap(category => category.children ?? [{ ...category, tile: '' }])
      .filter(
        leaf => isSettingsLeafVisible(leaf, access) && resolveSettingsKey(leaf.key) === leaf.key
      ),
  ]
}
/** Every routable settings leaf, ignoring the current account's visibility. */
export function allSettingsPages(): SettingsLeaf[] {
  return visibleSettingsPages({
    resolved: true,
    hideAdminOnly: false,
    showLearnerOnly: true,
    showGuardianOnly: true,
  })
}


const SETTINGS_PAGE_LABELS: Record<string, Lang> = {
  llm: { en: 'Language models', zh: '语言模型' },
  starters: { en: 'Conversation', zh: '对话' },
  connections: { en: 'Providers', zh: '提供方' },
  embedding: { en: 'Knowledge retrieval models', zh: '知识检索模型' },
  voice: { en: 'Voice services', zh: '语音服务' },
  workspace: { en: 'Workspaces', zh: '工作区' },
  knowledge: { en: 'Document Parsing', zh: '文档解析' },
  'data-migration': { en: 'Data & privacy', zh: '数据与隐私' },
}

/** Label used by the rail for a canonical settings page, matching its H1. */
export function settingsPageLabel(key: string, fallback: Lang): Lang {
  return SETTINGS_PAGE_LABELS[key] ?? fallback
}

/** Old links sometimes placed ?profile after the fragment. Preserve it too. */
export function legacySettingsDestination(hash: string, search: string): string {
  const [rawKey, hashQuery = ''] = hash.replace(/^#/, '').split('?')
  let key = 'general'
  try {
    key = resolveSettingsKey(decodeURIComponent(rawKey || 'general'))
  } catch {
    /* malformed old URL */
  }
  const known = new Set([
    ...extraPages.map(page => page.key),
    ...SETTINGS_CATEGORIES.flatMap(
      category => category.children?.map(leaf => leaf.key) ?? [category.key]
    ),
  ])
  if (!known.has(key)) key = 'general'
  const query = new URLSearchParams(search)
  new URLSearchParams(hashQuery).forEach((value, name) => query.set(name, value))
  return `/settings/${key}${query.size ? `?${query}` : ''}`
}
