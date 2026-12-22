// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
'use client'

import { useState } from 'react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { ChevronDown, Search, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import Tooltip from '@/shared/ui/Tooltip'
import { useSettingsAccess } from '@/features/settings/navigation/SettingsAccessProvider'
import {
  resolveSettingsKey,
  settingsAnchorHref,
  type Lang,
  type SettingsLeaf,
} from '@/features/settings/navigation/settings-nav'
import {
  MODEL_SETUP_PAGE,
  MODEL_SETTINGS_GROUP,
  SETTINGS_PAGE_GROUPS,
  settingsPageLabel,
  visibleSettingsPages,
} from '@/features/settings/navigation/settings-pages'

type NavigationGroup = {
  key: string
  label: Lang
  pages: SettingsLeaf[]
}

function SettingsPageLink({
  page,
  active,
  label,
  tr,
  onNavigate,
}: {
  page: SettingsLeaf
  active: 'page' | 'location' | undefined
  label: Lang
  tr: (label: Lang) => string
  onNavigate?: (key: string) => void
}) {
  return (
    <Tooltip label={tr(page.blurb)} as="div" side="right">
      <Link
        href={settingsAnchorHref(page.key)}
        scroll={false}
        onClick={() => onNavigate?.(page.key)}
        aria-current={active}
        data-tour={`tour-nav-${page.key}`}
        className={`flex min-h-9 items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-[var(--ring)] ${active ? 'bg-[var(--accent)] font-medium text-[var(--foreground)]' : 'text-[var(--foreground)] hover:bg-accent/60'}`}
      >
        <page.icon size={15} strokeWidth={1.8} className="shrink-0" />
        <span>{tr(label)}</span>
      </Link>
    </Tooltip>
  )
}

/**
 * The active group opens automatically. Remounting this list when that group
 * changes restores the default without discarding a reader's manual expansion
 * while they move between pages inside the same group.
 */
function CollapsibleSettingsGroups({
  groups,
  activeGroupKey,
  currentKey,
  tr,
  onNavigate,
}: {
  groups: NavigationGroup[]
  activeGroupKey: string
  currentKey: string
  tr: (label: Lang) => string
  onNavigate?: (key: string) => void
}) {
  const [openOverrides, setOpenOverrides] = useState<Record<string, boolean>>({})

  return (
    <>
      {groups
        .filter(group => group.pages.length)
        .map(group => {
          const overview = group.pages.find(page => page.key === MODEL_SETUP_PAGE.key)
          if (overview) {
            return (
              <div key={group.key} className="pt-3">
                <SettingsPageLink
                  page={overview}
                  active={currentKey === overview.key ? 'page' : activeGroupKey === group.key ? 'location' : undefined}
                  label={group.label}
                  tr={tr}
                  onNavigate={onNavigate}
                />
              </div>
            )
          }
          const expanded = openOverrides[group.key] ?? group.key === activeGroupKey
          const contentId = `settings-nav-${group.key}`
          return (
            <div key={group.key} className="mb-0.5">
              <button
                type="button"
                aria-expanded={expanded}
                aria-controls={contentId}
                onClick={() =>
                  setOpenOverrides(current => ({
                    ...current,
                    [group.key]: !expanded,
                  }))
                }
                className="flex w-full items-center justify-between rounded-lg px-2.5 pb-1.5 pt-5 text-left text-[12px] font-medium text-muted-foreground outline-none transition-colors hover:text-[var(--foreground)] focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
              >
                <span>{tr(group.label)}</span>
                <ChevronDown
                  size={14}
                  strokeWidth={1.8}
                  aria-hidden="true"
                  className={`shrink-0 transition-transform ${expanded ? 'rotate-180' : ''}`}
                />
              </button>
              {expanded ? (
                <div id={contentId} className="space-y-0.5">
                  {group.pages.map(page => (
                    <SettingsPageLink
                      key={page.key}
                      page={page}
                      active={currentKey === page.key ? 'page' : undefined}
                      label={settingsPageLabel(page.key, page.label)}
                      tr={tr}
                      onNavigate={onNavigate}
                    />
                  ))}
                </div>
              ) : null}
            </div>
          )
        })}
    </>
  )
}

export default function SettingsNav({ onNavigate }: { onNavigate?: (reselectedModel: boolean) => void }) {
  const { t, i18n } = useTranslation()
  const zh = i18n.language?.toLowerCase().startsWith('zh')
  const tr = (label: Lang) => (zh ? label.zh : label.en)
  const pathname = usePathname()
  const access = useSettingsAccess()
  const pages = visibleSettingsPages(access)
  const [query, setQuery] = useState('')
  const needle = query.trim().toLocaleLowerCase()
  const currentKey = resolveSettingsKey(pathname.split('/')[2] || 'general')
  const modelSetup = pages.some(page => page.key === MODEL_SETUP_PAGE.key)
  const navigate = (key: string) => {
    const modelLink = modelSetup && MODEL_SETTINGS_GROUP.keys.includes(key)
    if (modelLink) setQuery('')
    onNavigate?.(modelLink && key === currentKey)
  }
  const matches = pages.filter(page => {
    const group = SETTINGS_PAGE_GROUPS.find(group => group.keys.includes(page.key))
    // A family name should find the overview. Keep direct matches for individual services.
    const modelDetail = modelSetup && group === MODEL_SETTINGS_GROUP && page.key !== MODEL_SETUP_PAGE.key
    if (
      modelDetail &&
      page.key !== needle &&
      Object.values(group.label).some(label => label.toLowerCase().includes(needle))
    ) return false
    if (modelDetail && resolveSettingsKey(needle) === page.key) return true
    return [
      page.label.en,
      page.label.zh,
      page.blurb.en,
      page.blurb.zh,
      page.key,
      page.key === 'connections' ? 'API Key token base url 密钥 凭据 地址 供应商' : '',
      ...Object.values(settingsPageLabel(page.key, page.label)),
      ...Object.values(modelDetail ? {} : group?.label ?? {}),
      page.key === 'data-migration' ? '隐私 上传 云端 本地 密钥 加密 删除 导出 photos 照片 图片 扫描 扫描件 视觉 读图 scan scanned image vision privacy upload cloud local keys delete export' : '',
    ]
      .join(' ')
      .toLocaleLowerCase()
      .includes(needle)
  })
  const groups: NavigationGroup[] = SETTINGS_PAGE_GROUPS.map(group => ({
    key: group.key,
    label: group.label,
    pages: group.keys.flatMap(key => {
      const page = pages.find(item => item.key === key)
      return page ? [page] : []
    }),
  }))
  const activeGroupKey =
    groups.find(group => group.pages.some(page => currentKey === page.key))?.key ?? ''

  return (
    <nav aria-label={t('Settings sections')} className="flex min-h-0 flex-1 flex-col">
      <div className="relative mx-2.5 mb-2">
        <Search
          size={14}
          strokeWidth={1.8}
          className="pointer-events-none absolute left-2.5 top-3 text-[var(--muted-foreground)]"
        />
        <input
          aria-label={t('Search settings')}
          placeholder={t('Search settings')}
          value={query}
          onChange={event => setQuery(event.target.value)}
          className="w-full rounded-full bg-[var(--muted)] py-2.5 pl-8 pr-7 text-[13px] ring-1 ring-inset ring-transparent outline-none placeholder:text-muted-foreground/70 focus:ring-[var(--ring)]"
        />
        {query && (
          <button
            type="button"
            aria-label={t('Clear')}
            onClick={() => setQuery('')}
            className="absolute right-1.5 top-2.5 rounded p-0.5 text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
          >
            <X size={14} />
          </button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2.5 pb-6">
        {needle ? (
          <div className="mb-0.5">
            <p className="px-2.5 pb-1.5 pt-5 text-[12px] font-medium text-muted-foreground">
              {tr({ en: 'Search results', zh: '搜索结果' })}
            </p>
            <div className="space-y-0.5">
              {matches.map(page => (
                <SettingsPageLink
                  key={page.key}
                  page={page}
                  active={page.key === currentKey ? 'page' : undefined}
                  label={page.label}
                  tr={tr}
                  onNavigate={navigate}
                />
              ))}
            </div>
          </div>
        ) : (
          <CollapsibleSettingsGroups
            key={activeGroupKey || 'none'}
            groups={groups}
            activeGroupKey={activeGroupKey}
            currentKey={currentKey}
            tr={tr}
            onNavigate={navigate}
          />
        )}
        {needle && !matches.length && (
          <p className="px-2.5 py-5 text-[13px] text-[var(--muted-foreground)]">
            {t('No settings match “{{query}}”.', { query: query.trim() })}
          </p>
        )}
      </div>
    </nav>
  )
}
