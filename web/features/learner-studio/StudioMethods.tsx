'use client'

import { StudyWorkflowLinks } from './StudyWorkflowLinks'

import Link from 'next/link'
import { Download, Plus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { useAppShell } from '@/context/AppShellContext'
import { writeStoredResponseLanguage, type ResponseLanguage } from '@/context/app-shell-storage'
import { APP_LANGUAGES, type AppLanguage } from '@/i18n/languages'
import { getOwnLearnerProfile, type LearnerProfile } from '@/lib/profile-api'
import {
  createStudyMethod,
  deleteStudyMethod,
  editStudyMethod,
  getStudyMethods,
  saveTeachingStyle,
  studyMethodExportHref,
  type LocalLanguage,
  type StudyMethodCard,
  type StudyMethods,
  type SubjectFamily,
  type TeachingStyle,
} from '@/lib/study-reflection-api'
import { requestJson } from '@/shared/api/client'

import { StudioCard, StudioHero, StudioPill, StudioSectionHeading } from './StudioUI'
import { reflectionCopy, reflectionFamilies, teachingStyles } from './reflection-copy'
import { useAccountEpoch } from './shared'

const field =
  'rounded-lg border border-[var(--studio-border)] bg-[var(--studio-surface)] px-3 py-2 text-sm'
const muted = 'text-sm leading-6 text-[var(--studio-muted)]'

function MethodEditor({
  card,
  copy,
  onSave,
  onCancel,
}: {
  card?: StudyMethodCard
  copy: ReturnType<typeof reflectionCopy>
  onSave: (text: string, family: SubjectFamily) => Promise<void>
  onCancel: () => void
}) {
  const { t, family } = copy
  const [text, setText] = useState(card?.text ?? '')
  const [subject, setSubject] = useState<SubjectFamily>(card?.subject_family ?? 'general')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)

  async function save() {
    if (busy || !text.trim()) return
    setBusy(true)
    setFailed(false)
    try {
      await onSave(text.trim(), subject)
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form
      className="space-y-3"
      onSubmit={event => {
        event.preventDefault()
        void save()
      }}
    >
      <label className="block space-y-1.5 text-sm font-medium">
        {t('学法内容', 'Method text')}
        <textarea
          className={`${field} block w-full`}
          rows={2}
          maxLength={240}
          value={text}
          disabled={busy}
          onChange={event => setText(event.target.value)}
          placeholder={t('写下一条可以重复使用的做法', 'Describe one action you can repeat')}
        />
      </label>
      <label className="flex flex-wrap items-center gap-2 text-sm">
        {t('适用学科', 'Applies to')}
        <select
          className={field}
          value={subject}
          disabled={busy}
          onChange={event => setSubject(event.target.value as SubjectFamily)}
        >
          {reflectionFamilies.map(key => (
            <option key={key} value={key}>
              {family[key]}
            </option>
          ))}
        </select>
      </label>
      <div className="flex flex-wrap gap-2">
        <StudioPill type="submit" active disabled={busy || !text.trim()}>
          {busy ? t('正在保存…', 'Saving…') : t('保存学法卡', 'Save method card')}
        </StudioPill>
        <StudioPill disabled={busy} onClick={onCancel}>
          {t('取消', 'Cancel')}
        </StudioPill>
      </div>
      {failed ? (
        <p role="alert" className={muted}>
          {t('学法卡未保存。请刷新后重试。', 'Couldn’t save the card. Refresh and try again.')}
        </p>
      ) : null}
    </form>
  )
}

interface InterfaceLanguages {
  language: AppLanguage
  response_language: ResponseLanguage
}

function MethodContext({ copy }: { copy: ReturnType<typeof reflectionCopy> }) {
  const { t } = copy
  const { t: translate } = useTranslation()
  const shell = useAppShell()
  const [profile, setProfile] = useState<LearnerProfile | null>(null)
  const [languages, setLanguages] = useState<InterfaceLanguages | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    void getOwnLearnerProfile()
      .then(value => {
        if (!controller.signal.aborted) setProfile(value)
      })
      .catch(() => {})
    void requestJson<InterfaceLanguages>('/api/settings/ui', {
      scope: 'settings',
      signal: controller.signal,
    })
      .then(value => {
        if (!controller.signal.aborted) setLanguages(value)
      })
      .catch(() => {})
    return () => controller.abort()
  }, [])

  async function saveLanguage(patch: Partial<InterfaceLanguages>) {
    setSaving(true)
    setError(false)
    try {
      const result = await requestJson<InterfaceLanguages>('/api/settings/ui', {
        scope: 'settings',
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      })
      setLanguages(result)
      if (patch.language) shell.setLanguage(result.language)
      if (patch.response_language) writeStoredResponseLanguage(result.response_language)
    } catch {
      setError(true)
    } finally {
      setSaving(false)
    }
  }

  const profileFields = [
    [t('学校', 'School'), profile?.school],
    [t('专业', 'Major'), profile?.major],
    [t('年级', 'Year of study'), profile?.study_year],
    [
      t('目标', 'Goals'),
      profile?.goals
        ?.map(goal => [goal.course, goal.target, goal.exam_date].filter(Boolean).join(' · '))
        .join(' / '),
    ],
  ].filter(([, value]) => value)
  const responseOptions = ['zh', 'en'] as ResponseLanguage[]
  if (languages && !responseOptions.includes(languages.response_language))
    responseOptions.push(languages.response_language)

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <StudioCard>
        <StudioSectionHeading
          title={t('我的画像', 'My learning profile')}
          description={t(
            '用来调整难度和讲解方式，你可以随时清除。',
            'Used to adjust the difficulty and how explanations are taught. Clear it at any time.'
          )}
        />
        {profileFields.length ? (
          <dl className="mt-3 space-y-2">
            {profileFields.map(([label, value]) => (
              <div key={label} className="grid grid-cols-[auto_1fr] gap-3 text-sm">
                <dt className="text-[var(--studio-muted)]">{label}</dt>
                <dd className="break-words text-right">{value}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className={`${muted} mt-2`}>
            {t('还没有填写学习档案。', 'No learner profile fields are saved yet.')}
          </p>
        )}
        <Link
          href="/settings#learner-profile"
          className="mt-2 inline-flex min-h-10 items-center text-sm font-medium underline underline-offset-4"
        >
          {t('编辑学习档案', 'Edit learner profile')}
        </Link>
      </StudioCard>
      <StudioCard>
        <StudioSectionHeading title={t('语言', 'Languages')} />
        {languages ? (
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5 text-sm font-medium">
              {t('界面', 'Interface')}
              <select
                className={`${field} block w-full`}
                value={languages.language}
                disabled={saving}
                onChange={event =>
                  void saveLanguage({ language: event.target.value as AppLanguage })
                }
              >
                {APP_LANGUAGES.map(option => (
                  <option key={option.code} value={option.code}>
                    {translate(option.labelKey)}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1.5 text-sm font-medium">
              {t('讲解', 'Explanation')}
              <select
                className={`${field} block w-full`}
                value={languages.response_language}
                disabled={saving}
                onChange={event =>
                  void saveLanguage({ response_language: event.target.value as ResponseLanguage })
                }
              >
                {responseOptions.map(value => (
                  <option key={value} value={value}>
                    {value === 'zh' ? '中文' : value === 'en' ? 'English' : value}
                  </option>
                ))}
              </select>
            </label>
          </div>
        ) : (
          <Link
            href="/settings#general"
            className="mt-2 inline-flex min-h-10 items-center text-sm font-medium underline underline-offset-4"
          >
            {t('在设置中管理语言', 'Manage languages in Settings')}
          </Link>
        )}
        <dl className="mt-3 space-y-2 text-sm">
          <div className="flex justify-between gap-3">
            <dt className="text-[var(--studio-muted)]">{t('资料', 'Materials')}</dt>
            <dd>{t('跟随原文', 'Original language')}</dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-[var(--studio-muted)]">{t('作答', 'Your work')}</dt>
            <dd>{t('在各任务里选择', 'Set on each task')}</dd>
          </div>
        </dl>
        {error ? (
          <p role="alert" className={`${muted} mt-2`}>
            {t('语言未保存，请重试。', 'Couldn’t save the language. Try again.')}
          </p>
        ) : null}
      </StudioCard>
    </div>
  )
}

export default function StudioMethods() {
  const accountEpoch = useAccountEpoch()
  return <StudioMethodsScreen key={accountEpoch} />
}

function StudioMethodsScreen() {
  const { i18n } = useTranslation()
  const language: LocalLanguage = i18n.resolvedLanguage?.startsWith('zh') ? 'zh' : 'en'
  const copy = reflectionCopy(language)
  const { t, style, family, reason } = copy
  const [methods, setMethods] = useState<StudyMethods | null>(null)
  const [loadError, setLoadError] = useState(false)
  const [revision, setRevision] = useState(0)
  const [savingStyle, setSavingStyle] = useState(false)
  const [styleError, setStyleError] = useState(false)
  const [editor, setEditor] = useState<string | null>(null)
  const [remove, setRemove] = useState<string | null>(null)
  const [removing, setRemoving] = useState(false)
  const [removeError, setRemoveError] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    void getStudyMethods(controller.signal)
      .then(result => {
        if (!controller.signal.aborted) {
          setMethods(result)
          setLoadError(false)
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoadError(true)
      })
    return () => controller.abort()
  }, [revision])

  async function chooseStyle(value: TeachingStyle) {
    setSavingStyle(true)
    setStyleError(false)
    try {
      const saved = await saveTeachingStyle(value)
      setMethods(current =>
        current ? { ...current, teaching_style: saved.teaching_style } : saved
      )
    } catch {
      setStyleError(true)
    } finally {
      setSavingStyle(false)
    }
  }

  async function saveCard(text: string, subject: SubjectFamily, previous?: StudyMethodCard) {
    const saved = previous
      ? await editStudyMethod(previous, text, subject)
      : await createStudyMethod(text, subject)
    setMethods(current =>
      current
        ? {
            ...current,
            cards: previous
              ? current.cards.map(card => (card.id === saved.id ? saved : card))
              : [saved, ...current.cards],
          }
        : current
    )
    setEditor(null)
  }

  async function removeCard(card: StudyMethodCard) {
    if (removing) return
    setRemoving(true)
    setRemoveError(false)
    try {
      await deleteStudyMethod(card)
      setMethods(current =>
        current ? { ...current, cards: current.cards.filter(item => item.id !== card.id) } : current
      )
      setRemove(null)
    } catch {
      setRemoveError(true)
    } finally {
      setRemoving(false)
    }
  }

  return (
    <main className="studio-page space-y-4">
      <StudyWorkflowLinks active="methods" />
      <StudioHero
        title={t('我的学法', 'My study methods')}
        description={
          methods
            ? t(
                `当前讲解方式为「${style[methods.teaching_style]}」。`,
                `Your default teaching style is “${style[methods.teaching_style]}”.`
              )
            : t('选择希望助手如何讲解。', 'Choose how you would like explanations taught.')
        }
        actions={
          methods ? (
            <div className="flex flex-wrap gap-2">
              <a className="studio-pill" href={studyMethodExportHref('skill')}>
                <Download size={15} aria-hidden="true" />
                {t('导出 SKILL.md', 'Export SKILL.md')}
              </a>
              <a className="studio-pill" href={studyMethodExportHref('markdown')}>
                {t('导出 Markdown', 'Export Markdown')}
              </a>
            </div>
          ) : null
        }
      />
      {!methods ? (
        <StudioCard>
          <p role={loadError ? 'alert' : 'status'} className={muted}>
            {loadError
              ? t('无法读取学法。', 'Couldn’t load your methods.')
              : t('正在读取学法…', 'Loading your methods…')}
          </p>
          {loadError ? (
            <StudioPill className="mt-2" onClick={() => setRevision(value => value + 1)}>
              {t('重试', 'Retry')}
            </StudioPill>
          ) : null}
        </StudioCard>
      ) : null}
      {methods ? (
        <>
          <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
            <StudioCard>
              <StudioSectionHeading title={t('讲解方式', 'Teaching style')} />
              <div className="mt-3 flex flex-wrap gap-2">
                {teachingStyles.map(value => (
                  <StudioPill
                    key={value}
                    active={value === methods.teaching_style}
                    aria-pressed={value === methods.teaching_style}
                    disabled={savingStyle}
                    onClick={() => void chooseStyle(value)}
                  >
                    {style[value]}
                  </StudioPill>
                ))}
              </div>
              {styleError ? (
                <p role="alert" className={`${muted} mt-2`}>
                  {t('讲解方式未保存，请重试。', 'Couldn’t save the teaching style. Try again.')}
                </p>
              ) : null}
            </StudioCard>
            <StudioCard>
              <StudioSectionHeading
                title={t('学科', 'Subject families')}
                description={t(
                  '学习空间的学科和通用学法一起决定本轮适用的学法卡。',
                  'The tutor selects method cards for the current subject, including general study methods.'
                )}
              />
              <ul className="mt-3 flex flex-wrap gap-2">
                {reflectionFamilies.map(key => (
                  <li
                    key={key}
                    className="rounded-full bg-[var(--studio-accent-wash)] px-3 py-1.5 text-xs"
                  >
                    {family[key]}
                  </li>
                ))}
              </ul>
            </StudioCard>
          </div>
          <StudioCard>
            <StudioSectionHeading
              title={t('我的学法卡', 'My method cards')}
              actions={
                <StudioPill active disabled={editor !== null} onClick={() => setEditor('new')}>
                  <Plus size={16} aria-hidden="true" />
                  {t('添加学法卡', 'Add method card')}
                </StudioPill>
              }
            />
            {editor === 'new' ? (
              <div className="mt-4 rounded-xl border border-[var(--studio-border)] p-3.5">
                <MethodEditor
                  copy={copy}
                  onCancel={() => setEditor(null)}
                  onSave={(text, subject) => saveCard(text, subject)}
                />
              </div>
            ) : null}
            {methods.cards.length ? (
              <ul className="mt-3 space-y-2">
                {methods.cards.map(card => (
                  <li
                    key={card.id}
                    className="rounded-xl border border-[var(--studio-border)] p-3.5"
                  >
                    {editor === card.id ? (
                      <MethodEditor
                        card={card}
                        copy={copy}
                        onCancel={() => setEditor(null)}
                        onSave={(text, subject) => saveCard(text, subject, card)}
                      />
                    ) : (
                      <div className="grid gap-2 sm:grid-cols-[1fr_auto]">
                        <div className="min-w-0">
                          <p className="break-words text-sm font-semibold">{card.text}</p>
                          <p className="mt-1 break-words text-xs text-[var(--studio-muted)]">
                            {family[card.subject_family]} ·{' '}
                            {card.evidence
                              ? t(
                                  `来自 ${card.evidence.week_start} 周复盘 · ${reason[card.evidence.reason]} ${card.evidence.count} 次`,
                                  `Confirmed from the ${card.evidence.week_start} review · ${reason[card.evidence.reason]} (${card.evidence.count})`
                                )
                              : t('我自己写的', 'Written by you')}
                          </p>
                        </div>
                        {remove === card.id ? (
                          <div className="flex flex-wrap items-center gap-2">
                            <StudioPill disabled={removing} onClick={() => void removeCard(card)}>
                              {t('确认删除学法卡', 'Confirm deletion')}
                            </StudioPill>
                            <StudioPill disabled={removing} onClick={() => setRemove(null)}>
                              {t('取消', 'Cancel')}
                            </StudioPill>
                            {removeError ? (
                              <p role="alert" className={muted}>
                                {t(
                                  '未能删除，请刷新后重试。',
                                  'Couldn’t delete. Refresh and try again.'
                                )}
                              </p>
                            ) : null}
                          </div>
                        ) : (
                          <div className="flex flex-wrap gap-2">
                            <StudioPill
                              disabled={editor !== null || remove !== null}
                              onClick={() => setEditor(card.id)}
                            >
                              {t('编辑', 'Edit')}
                            </StudioPill>
                            <StudioPill
                              disabled={editor !== null || remove !== null}
                              onClick={() => {
                                setRemove(card.id)
                                setRemoveError(false)
                              }}
                            >
                              {t('删除', 'Delete')}
                            </StudioPill>
                          </div>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            ) : editor !== 'new' ? (
              <p className={`${muted} mt-3`}>
                {t(
                  '还没有学法卡。先记下一个有效的做法，或从复盘保存建议。',
                  'Write one action that works for you or save a suggestion from your weekly review.'
                )}
              </p>
            ) : null}
          </StudioCard>
          <MethodContext copy={copy} />
        </>
      ) : null}
    </main>
  )
}
