'use client'

import { dateForCalendarDay } from './study-calendar'
import { useLocalCalendarDay } from '@/hooks/useLocalCalendarDay'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import {
  ArrowRight,
  BookOpen,
  Check,
  ChevronDown,
  Cloud,
  Cpu,
  ExternalLink,
  FlaskConical,
  Globe2,
  GraduationCap,
  Target,
} from 'lucide-react'
import { useEffect, useId, useRef, useState, type ReactNode, type RefObject } from 'react'

import { RegistryModelIdField } from '@/components/settings/RegistryControls'
import { useAppShell } from '@/context/AppShellContext'
import { writeStoredResponseLanguage } from '@/context/app-shell-storage'
import {
  getLocalStudyModels,
  getStudioSetup,
  saveStudioSetup,
  saveStudyModel,
  testStudyModel,
  type ConnectionStatus,
  type LocalSetupProvider,
  type SetupLanguage,
  type SetupProvider,
  type StudioSetupState,
  type StudyIntent,
} from '@/lib/studio-setup-api'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { modelUsageCost } from '@/lib/usage-statistics'

import { StudioCard, StudioHero, StudioSectionHeading } from './StudioUI'
import { ImportPrivacy } from '@/features/learner-studio/ImportPrivacy'
import { useFileFirstCourseImport } from './StudioQuickAsk'
import { featuredSetupProviders, recommendedSetupModels, setupCopy } from './setup-copy'

const inputStyle =
  'block min-h-11 w-full rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)]'
const primary =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-[var(--primary)] px-5 py-2.5 text-sm font-semibold text-[var(--primary-foreground)] transition-opacity hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-50'
const secondary =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-full border border-[var(--border)] px-4 py-2 text-sm font-medium hover:bg-[var(--muted)] disabled:opacity-50'
const textButton =
  'inline-flex min-h-10 items-center rounded-sm px-1 text-sm font-medium text-[var(--muted-foreground)] hover:text-[var(--foreground)] disabled:opacity-50'
const alertAction =
  'inline-flex min-h-10 items-center justify-center gap-2 rounded-full border border-[var(--border)] bg-[var(--background)] px-3 text-xs font-medium outline-none transition-[background-color,box-shadow,transform] duration-150 hover:bg-[var(--muted)] active:scale-[0.98] focus-visible:ring-2 focus-visible:ring-[var(--ring)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--background)] disabled:opacity-50 disabled:active:scale-100'
const optionStyle =
  'group flex min-h-20 w-full items-center gap-3 rounded-2xl border border-[var(--border)] px-4 py-3 text-left transition-colors hover:bg-[var(--muted)]/45 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)] aria-pressed:border-[var(--primary)] aria-pressed:bg-[var(--muted)]'
const pathCardStyle =
  'group flex h-full min-h-36 w-full items-start gap-4 rounded-3xl border border-[var(--border)] bg-[var(--background)] p-5 text-left transition-[background-color,border-color,box-shadow,transform] duration-150 hover:border-[color-mix(in_srgb,var(--primary)_45%,var(--border))] hover:bg-[var(--muted)]/35 active:scale-[0.99] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100'
const languageNames = { zh: '简体中文', en: 'English' }

type SetupCopy = (typeof setupCopy)[SetupLanguage]

function Option({
  icon,
  title,
  description,
  checked,
  onClick,
  disabled,
}: {
  icon: ReactNode
  title: string
  description?: string
  checked?: boolean
  onClick: () => void
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      aria-pressed={checked}
      onClick={onClick}
      disabled={disabled}
      className={optionStyle}
    >
      <span
        aria-hidden="true"
        className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-[var(--muted)] text-[var(--foreground)]"
      >
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block break-words text-sm font-semibold">{title}</span>
        {description ? (
          <span className="mt-1 block text-xs leading-5 text-[var(--muted-foreground)]">
            {description}
          </span>
        ) : null}
      </span>
      {checked ? <Check aria-hidden="true" size={16} className="shrink-0" /> : null}
    </button>
  )
}

function PathChoice({
  icon,
  title,
  description,
  onClick,
  disabled,
  buttonRef,
}: {
  icon: ReactNode
  title: string
  description: string
  onClick: () => void
  disabled?: boolean
  buttonRef?: RefObject<HTMLButtonElement | null>
}) {
  const titleId = useId()
  const descriptionId = useId()
  return (
    <button
      ref={buttonRef}
      type="button"
      aria-labelledby={titleId}
      aria-describedby={descriptionId}
      onClick={onClick}
      disabled={disabled}
      className={pathCardStyle}
    >
      <span
        aria-hidden="true"
        className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-[var(--muted)] text-[var(--foreground)]"
      >
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span id={titleId} className="block text-base font-semibold tracking-tight">
          {title}
        </span>
        <span
          id={descriptionId}
          className="mt-2 block text-sm leading-6 text-[var(--muted-foreground)]"
        >
          {description}
        </span>
      </span>
      <ArrowRight
        aria-hidden="true"
        size={17}
        className="mt-1 shrink-0 text-[var(--muted-foreground)] transition-transform group-hover:translate-x-0.5"
      />
    </button>
  )
}

function Estimate({ copy, language }: { copy: SetupCopy; language: SetupLanguage }) {
  const today = useLocalCalendarDay()
  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')
  const inputRate = Number(input)
  const outputRate = Number(output)
  const valid =
    input.trim() &&
    output.trim() &&
    [inputRate, outputRate].every(rate => Number.isFinite(rate) && rate >= 0)
  const [minCost, maxCost] = [30, 120].map(requests =>
    modelUsageCost(requests * 4_000, requests * 1_000, inputRate, outputRate)
  )
  const format = new Intl.NumberFormat(language, { maximumFractionDigits: 4 })
  return (
    <details className="rounded-xl border border-[var(--border)] p-3.5 text-sm">
      <summary className="cursor-pointer font-medium">{copy.estimate}</summary>
      <p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">{copy.estimateHelp}</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="space-y-1.5 text-xs font-medium">
          {copy.inputRate}
          <input
            className={inputStyle}
            type="number"
            inputMode="decimal"
            min="0"
            step="any"
            value={input}
            onChange={event => setInput(event.target.value)}
          />
        </label>
        <label className="space-y-1.5 text-xs font-medium">
          {copy.outputRate}
          <input
            className={inputStyle}
            type="number"
            inputMode="decimal"
            min="0"
            step="any"
            value={output}
            onChange={event => setOutput(event.target.value)}
          />
        </label>
      </div>
      {today && valid && minCost !== null && maxCost !== null ? (
        <p className="mt-3 text-xs leading-5" role="status">
          {copy.cost(
            `${format.format(minCost)}–${format.format(maxCost)}`,
            new Intl.DateTimeFormat(language).format(dateForCalendarDay(today))
          )}
        </p>
      ) : null}
    </details>
  )
}

function providerLabel(provider: SetupProvider, lang: SetupLanguage) {
  if (provider.binding === 'custom') {
    return lang === 'zh' ? 'OpenAI 兼容端点' : 'OpenAI-compatible endpoint'
  }
  return featuredSetupProviders[provider.binding]?.label[lang] ?? provider.label
}

function endpointForDisplay(value: string) {
  // The destination is user-controlled text. Strip URL userinfo even when the
  // pasted endpoint is malformed, and redact common credential query parameters
  // before any of it is rendered back to the page.
  const trimmed = value.trim()
  const scheme = trimmed.match(/^([a-z][a-z0-9+.-]*:\/\/)(.*)$/i)
  const protocolRelative = !scheme && trimmed.startsWith('//')
  const prefix = scheme?.[1] ?? (protocolRelative ? '//' : '')
  const rest = scheme?.[2] ?? (protocolRelative ? trimmed.slice(2) : trimmed)
  const authorityEnd = rest.search(/[/?#]/)
  const authority = authorityEnd === -1 ? rest : rest.slice(0, authorityEnd)
  const suffix = authorityEnd === -1 ? '' : rest.slice(authorityEnd)
  const userinfoEnd = authority.lastIndexOf('@')
  const safeAuthority = userinfoEnd === -1 ? authority : authority.slice(userinfoEnd + 1)
  return `${prefix}${safeAuthority}${suffix}`.replace(
    /([?#&](?:x[-_]api[-_]key|api[-_]?key|access[-_]token|subscription[-_]key|token|key)=)[^\s&#]*/gi,
    '$1'
  )
}

export default function StudioSetup() {
  const router = useRouter()
  const shell = useAppShell()
  const [languageChoice, setLanguageChoice] = useState<SetupLanguage | null>(null)
  const language = languageChoice ?? (shell.language === 'zh' ? 'zh' : 'en')
  const [step, setStep] = useState(0)
  const [settings, setSettings] = useState<StudioSetupState | null>(null)
  const [settingsFailed, setSettingsFailed] = useState(false)
  const [provider, setProvider] = useState<SetupProvider | null>(null)
  const [more, setMore] = useState(false)
  const [model, setModel] = useState('')
  const [localTools, setLocalTools] = useState(false)
  const [apiKey, setApiKey] = useState('')
  const [intent, setIntent] = useState<StudyIntent | null>(null)
  const [localModels, setLocalModels] = useState<Record<LocalSetupProvider, string[]> | null>(null)
  const [busy, setBusy] = useState<'test' | 'save' | 'scan' | 'finish' | null>(null)
  const [result, setResult] = useState<ConnectionStatus | null>(null)
  const [modelSaveFailed, setModelSaveFailed] = useState(false)
  const [finishFailed, setFinishFailed] = useState(false)
  const profileId = useRef<string | null>(null)
  const section = useRef<HTMLElement>(null)
  const sampleChoice = useRef<HTMLButtonElement>(null)
  const languageLabelId = useId()
  const copy = setupCopy[language]
  const fileImport = useFileFirstCourseImport({
    scope: activeWorkspaceId(),
    navigate: href => router.replace(href),
    beforeCreate: {
      run: () => savePreferences(true),
      failureMessage: copy.importSetupFailed,
    },
  })

  async function loadSettings(signal?: AbortSignal) {
    setSettingsFailed(false)
    try {
      const state = await getStudioSetup(signal)
      if (signal?.aborted) return
      setSettings(state)
      setIntent(state.intent)
    } catch {
      if (!signal?.aborted) setSettingsFailed(true)
    }
  }

  useEffect(() => {
    const controller = new AbortController()
    void loadSettings(controller.signal)
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (step === 0) sampleChoice.current?.focus()
    else section.current?.focus()
  }, [step])

  function setPreferredLanguage(value: SetupLanguage) {
    setLanguageChoice(value)
    shell.setLanguage(value)
  }

  function updateModel(value: string) {
    setModel(value)
    setResult(null)
    setLocalTools(false)
  }

  function updateBaseUrl(value: string) {
    setProvider(current => (current ? { ...current, base_url: value } : current))
    setResult(null)
  }

  function chooseProvider(value: SetupProvider) {
    if (provider?.binding !== value.binding) {
      setApiKey('')
      updateModel('')
      setModelSaveFailed(false)
      profileId.current = null
    }
    setProvider(value)
    setStep(2)
  }

  function clearModelDraft() {
    setApiKey('')
    updateModel('')
    setProvider(null)
    profileId.current = null
  }

  function continueToIntent() {
    clearModelDraft()
    setStep(3)
  }

  function showSamples() {
    void finish('/studio#studio-samples', false)
  }

  async function scanLocalModels() {
    setBusy('scan')
    try {
      setLocalModels(await getLocalStudyModels())
    } catch {
      setLocalModels({ ollama: [], lm_studio: [] })
    } finally {
      setBusy(null)
    }
  }

  async function verifyModel() {
    if (!provider || !model.trim() || (!provider.local && !apiKey.trim())) return
    setBusy('test')
    setResult(null)
    setModelSaveFailed(false)
    try {
      const checked = await testStudyModel(provider, model.trim(), apiKey.trim())
      setResult(checked.status)
    } catch {
      setResult('failed')
    } finally {
      setBusy(null)
    }
  }

  async function persistModel(allowUntested = false) {
    const untestedSaveable = result === 'empty' || result === 'unsupported'
    if (!provider || (result !== 'connected' && !(allowUntested && untestedSaveable))) return
    setBusy('save')
    setModelSaveFailed(false)
    try {
      profileId.current ??= crypto.randomUUID()
      await saveStudyModel(
        provider,
        model.trim(),
        apiKey.trim(),
        profileId.current,
        provider.local ? localTools : undefined
      )
      setSettings(current => (current ? { ...current, configured: true } : current))
      continueToIntent()
    } catch {
      setModelSaveFailed(true)
    } finally {
      setBusy(null)
    }
  }

  async function savePreferences(keepIntent: boolean) {
    const preferred = languageChoice ?? (settings?.completed === false ? language : null)
    await saveStudioSetup(preferred, keepIntent ? intent : null)
    if (preferred) {
      shell.setLanguage(preferred)
      writeStoredResponseLanguage(preferred)
    }
  }

  async function finish(href: string, keepIntent: boolean) {
    setFinishFailed(false)
    setBusy('finish')
    try {
      await savePreferences(keepIntent)
      router.replace(scopedUrl(href))
    } catch {
      setFinishFailed(true)
    } finally {
      setBusy(null)
    }
  }

  const featured = Object.keys(featuredSetupProviders).flatMap(
    binding => settings?.providers.find(option => option.binding === binding) ?? []
  )
  const localProviders = settings?.providers.filter(option => option.local) ?? []
  const additional =
    settings?.providers.filter(
      option => !option.local && !(option.binding in featuredSetupProviders)
    ) ?? []
  const links = provider ? featuredSetupProviders[provider.binding] : undefined
  const installed = provider?.local
    ? localModels?.[provider.binding as LocalSetupProvider]
    : undefined
  const modelOptions = provider?.local
    ? (installed ?? [])
    : provider
      ? (recommendedSetupModels[provider.binding] ?? [])
      : []
  const errorResult = result && result !== 'connected' ? result : null
  const canSaveUntested = errorResult === 'empty' || errorResult === 'unsupported'
  const readyToTest = Boolean(
    provider &&
    model.trim() &&
    (provider.local || apiKey.trim()) &&
    (provider.binding !== 'custom' || provider.base_url.trim())
  )
  const firstStepBusy = !!busy || fileImport.busy
  const canSkip = !firstStepBusy && !finishFailed

  return (
    <main className="mx-auto w-full max-w-[56rem] px-4 pb-10 pt-5 sm:px-7 sm:pt-9">
      <StudioHero
        title={copy.title}
        actions={
          finishFailed ? (
            <Link className={textButton} href={scopedUrl('/studio?setup=skip')}>
              {copy.finishWithoutSaving}
            </Link>
          ) : (
            <button
              type="button"
              className={textButton}
              disabled={!canSkip}
              onClick={() => void finish('/studio', false)}
            >
              {copy.skip}
            </button>
          )
        }
      >
        <ol className="grid grid-cols-4 gap-2" aria-label={copy.title}>
          {copy.steps.map((label, index) => (
            <li
              key={label}
              aria-current={index === Math.min(step, copy.steps.length - 1) ? 'step' : undefined}
              className={`border-t-2 pt-2 text-[11px] leading-tight sm:text-xs ${index <= Math.min(step, copy.steps.length - 1) ? 'border-[var(--primary)] font-semibold' : 'border-[var(--border)] text-[var(--muted-foreground)]'}`}
            >
              {label}
            </li>
          ))}
        </ol>
      </StudioHero>

      <StudioCard className="mt-4">
        <section ref={section} tabIndex={-1} className="outline-none transition-none">
          {step === 0 ? (
            <>
              <div className="flex items-center gap-2">
                <Globe2 aria-hidden="true" size={15} className="text-[var(--muted-foreground)]" />
                <span
                  id={languageLabelId}
                  className="text-xs font-medium text-[var(--muted-foreground)]"
                >
                  {copy.language}
                </span>
                <div
                  role="group"
                  aria-labelledby={languageLabelId}
                  className="inline-flex rounded-full border border-[var(--border)] p-0.5"
                >
                  {(['zh', 'en'] as const).map(value => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={language === value}
                      disabled={!!busy}
                      onClick={() => setPreferredLanguage(value)}
                      className={`min-h-8 rounded-full px-3 text-xs font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-[var(--ring)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--background)] disabled:opacity-50 ${
                        language === value
                          ? 'bg-[var(--foreground)] text-[var(--background)]'
                          : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
                      }`}
                    >
                      {languageNames[value]}
                    </button>
                  ))}
                </div>
              </div>
              <StudioSectionHeading className="mt-5" title={copy.choosePath} />
              <div className="mt-5 grid items-stretch gap-3 sm:grid-cols-2">
                <PathChoice
                  buttonRef={sampleChoice}
                  icon={<FlaskConical size={20} />}
                  title={copy.sampleCard}
                  description={copy.sampleCardHelp}
                  disabled={!!busy}
                  onClick={showSamples}
                />
                <PathChoice
                  icon={<Cloud size={20} />}
                  title={copy.connectCard}
                  description={copy.connectCardHelp}
                  disabled={!!busy}
                  onClick={() => setStep(1)}
                />
              </div>
            </>
          ) : null}

          {step === 1 ? (
            <>
              <StudioSectionHeading title={copy.provider} />
              {settings ? (
                <div className="mt-5 space-y-5">
                  <div>
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                      <h3 className="text-sm font-semibold">{copy.cloud}</h3>
                      <span className="text-xs text-[var(--muted-foreground)]">
                        {copy.unverified}
                      </span>
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {featured.map(option => (
                        <Option
                          key={option.binding}
                          icon={<Cloud size={17} />}
                          title={providerLabel(option, language)}
                          disabled={!!busy}
                          onClick={() => chooseProvider(option)}
                        />
                      ))}
                      <button
                        type="button"
                        className={optionStyle}
                        aria-expanded={more}
                        onClick={() => setMore(!more)}
                      >
                        <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-[var(--muted)]">
                          <ChevronDown size={17} aria-hidden="true" />
                        </span>
                        <span className="text-sm font-semibold">{copy.more}</span>
                      </button>
                    </div>
                    {more ? (
                      <div className="mt-2 rounded-xl border border-[var(--border)] p-3.5">
                        <label className="block space-y-1.5 text-xs font-medium">
                          {copy.more}
                          <select
                            value=""
                            className={inputStyle}
                            disabled={!!busy}
                            onChange={event => {
                              const option = additional.find(
                                item => item.binding === event.target.value
                              )
                              if (option) chooseProvider(option)
                            }}
                          >
                            <option value="" disabled>
                              {copy.more}
                            </option>
                            {additional.map(option => (
                              <option key={option.binding} value={option.binding}>
                                {providerLabel(option, language)}
                              </option>
                            ))}
                          </select>
                        </label>
                        <Link
                          className={`${textButton} underline underline-offset-4`}
                          href="/settings#models"
                        >
                          {copy.modelSettings}
                        </Link>
                      </div>
                    ) : null}
                  </div>
                  <div>
                    <h3 className="mb-1 text-sm font-semibold">
                      {copy.local}{' '}
                      <span className="ml-1 text-xs font-normal text-[var(--muted-foreground)]">
                        {copy.experiment}
                      </span>
                    </h3>
                    <p className="mb-2 text-xs leading-5 text-[var(--muted-foreground)]">
                      {copy.localHelp}
                    </p>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {localProviders.map(option => (
                        <Option
                          key={option.binding}
                          icon={<Cpu size={17} />}
                          title={option.label}
                          disabled={!!busy}
                          onClick={() => chooseProvider(option)}
                        />
                      ))}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="mt-4">
                  <p role="status" className="text-sm text-[var(--muted-foreground)]">
                    {settingsFailed ? copy.unavailable : copy.loading}
                  </p>
                  {settingsFailed ? (
                    <button
                      type="button"
                      className={textButton}
                      onClick={() => void loadSettings()}
                    >
                      {copy.retry}
                    </button>
                  ) : null}
                </div>
              )}
              <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
                <button className={textButton} onClick={() => setStep(0)} disabled={!!busy}>
                  {copy.back}
                </button>
                <button className={secondary} onClick={showSamples} disabled={!!busy}>
                  {copy.sampleExit}
                </button>
              </div>
            </>
          ) : null}

          {step === 2 && provider ? (
            <>
              <StudioSectionHeading
                title={`${copy.connect} · ${providerLabel(provider, language)}`}
                description={copy.routePrivacy}
              />
              {links ? (
                <div className="my-4 flex flex-wrap gap-2">
                  <a className={secondary} href={links.key} target="_blank" rel="noreferrer">
                    {copy.providerKey}
                    <ExternalLink size={13} aria-hidden="true" />
                  </a>
                  <a className={secondary} href={links.pricing} target="_blank" rel="noreferrer">
                    {copy.officialPricing}
                    <ExternalLink size={13} aria-hidden="true" />
                  </a>
                </div>
              ) : null}
              <div className="mt-4 space-y-4">
                {provider.local ? (
                  <div>
                    <button
                      type="button"
                      className={secondary}
                      disabled={!!busy}
                      onClick={() => void scanLocalModels()}
                    >
                      <Cpu size={15} aria-hidden="true" />
                      {busy === 'scan' ? copy.scanning : copy.scan}
                    </button>
                    {localModels && !installed?.length ? (
                      <p role="status" className="mt-2 text-xs text-[var(--muted-foreground)]">
                        {copy.noLocal}
                      </p>
                    ) : null}
                  </div>
                ) : null}
                <div className="grid items-start gap-3 sm:grid-cols-2">
                  {provider.binding === 'custom' ? (
                    <div className="space-y-1.5 sm:col-span-2">
                      <label className="block space-y-1.5 text-sm font-medium">
                        {copy.baseUrl}
                        <input
                          type="url"
                          inputMode="url"
                          autoComplete="off"
                          autoCapitalize="none"
                          spellCheck={false}
                          aria-describedby="setup-base-url-hint"
                          placeholder={copy.baseUrlPlaceholder}
                          className={inputStyle}
                          value={provider.base_url}
                          disabled={!!busy}
                          onChange={event => updateBaseUrl(event.target.value)}
                        />
                      </label>
                      <span
                        id="setup-base-url-hint"
                        className="block text-xs leading-5 text-[var(--muted-foreground)]"
                      >
                        {copy.baseUrlHint}
                      </span>
                    </div>
                  ) : null}
                  <div className="space-y-1.5">
                    <label className="block space-y-1.5 text-sm font-medium">
                      {provider.local ? copy.optionalKey : copy.developerKeyLabel}
                      <input
                        type="password"
                        autoComplete="off"
                        autoCapitalize="none"
                        spellCheck={false}
                        aria-describedby={provider.local ? undefined : 'setup-key-plain'}
                        className={inputStyle}
                        value={apiKey}
                        disabled={!!busy}
                        onChange={event => {
                          setApiKey(event.target.value)
                          setResult(null)
                        }}
                      />
                    </label>
                    {provider.local ? null : (
                      <>
                        <p
                          id="setup-key-plain"
                          className="text-xs leading-5 text-[var(--muted-foreground)]"
                        >
                          {copy.developerKeyExplanation}
                        </p>
                        <details className="rounded-lg border border-[var(--border)] px-3 py-2 text-xs leading-5">
                          <summary className="cursor-pointer font-medium">
                            {copy.developerKeyDetails}
                          </summary>
                          <ul className="mt-2 list-disc space-y-1 pl-4 text-[var(--muted-foreground)]">
                            {copy.developerKeyTips.map(tip => (
                              <li key={tip}>{tip}</li>
                            ))}
                          </ul>
                        </details>
                      </>
                    )}
                  </div>
                  <RegistryModelIdField
                    label={copy.modelId}
                    value={model}
                    options={modelOptions}
                    placeholder={modelOptions[0]}
                    disabled={!!busy}
                    onChange={updateModel}
                  />
                </div>
                <p
                  id="setup-model-hint"
                  className="text-xs leading-5 text-[var(--muted-foreground)]"
                >
                  {provider.local ? copy.localModelHint : copy.modelHint}
                </p>
                {provider.local ? (
                  <div className="space-y-1">
                    <label className="inline-flex min-h-8 items-center gap-2 text-sm font-medium">
                      <input
                        type="checkbox"
                        checked={localTools}
                        disabled={!model.trim() || !!busy}
                        onChange={event => setLocalTools(event.target.checked)}
                        aria-describedby="setup-local-tools-hint"
                        className="size-4 accent-[var(--primary)]"
                      />
                      {copy.toolsSupported}
                    </label>
                    <p
                      id="setup-local-tools-hint"
                      className="text-xs leading-5 text-[var(--muted-foreground)]"
                    >
                      {copy.toolsHelp}
                    </p>
                  </div>
                ) : null}
                <div className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/35 p-3 text-xs leading-5">
                  {provider.base_url.trim() ? (
                    <p className="break-all font-medium">
                      {copy.sentTo(endpointForDisplay(provider.base_url.trim()))}
                    </p>
                  ) : null}
                  <p className="mt-1 text-[var(--muted-foreground)]">
                    {provider.local ? copy.localPrivacy : copy.cloudPrivacy}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className={result === 'connected' ? secondary : primary}
                    disabled={!readyToTest || !!busy}
                    onClick={() => void verifyModel()}
                  >
                    {busy === 'test' ? copy.testing : copy.test}
                  </button>
                  {result === 'connected' ? (
                    <button
                      type="button"
                      className={primary}
                      disabled={!!busy}
                      onClick={() => void persistModel()}
                    >
                      {busy === 'save' ? copy.saving : copy.useModel}
                      <ArrowRight size={15} aria-hidden="true" />
                    </button>
                  ) : null}
                </div>
                {result === 'connected' ? (
                  <p className="text-sm" role="status">
                    {copy.statuses.connected}
                  </p>
                ) : null}
                {modelSaveFailed ? (
                  <p role="alert" className="text-sm">
                    {copy.modelSaveFailed}
                  </p>
                ) : null}
                {errorResult ? (
                  <div
                    role="alert"
                    data-connection-status={errorResult}
                    className="rounded-xl border border-red-200 bg-red-50/70 p-3.5 text-sm dark:border-red-900 dark:bg-red-950/40"
                  >
                    <p className="font-medium">{copy.nextStep}</p>
                    <p className="mt-1 leading-6">
                      {copy.statuses[errorResult] ?? copy.statuses.failed}
                    </p>
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      {canSaveUntested ? (
                        <button
                          type="button"
                          className={alertAction}
                          disabled={!!busy}
                          onClick={() => void persistModel(true)}
                        >
                          {busy === 'save' ? copy.saving : copy.saveUntested}
                        </button>
                      ) : null}
                      <button
                        type="button"
                        className={alertAction}
                        disabled={!!busy}
                        onClick={() => setStep(1)}
                      >
                        {copy.changeProvider}
                      </button>
                      <button
                        type="button"
                        className={alertAction}
                        disabled={!!busy}
                        onClick={showSamples}
                      >
                        {copy.sampleExit}
                      </button>
                    </div>
                  </div>
                ) : null}
                {links ? <Estimate key={provider.binding} copy={copy} language={language} /> : null}
              </div>
              {!errorResult ? (
                <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
                  <button className={textButton} disabled={!!busy} onClick={() => setStep(1)}>
                    {copy.changeProvider}
                  </button>
                  <button className={secondary} disabled={!!busy} onClick={showSamples}>
                    {copy.sampleExit}
                  </button>
                </div>
              ) : null}
            </>
          ) : null}

          {step === 3 ? (
            <>
              <StudioSectionHeading title={copy.intent} />
              <div className="mt-5 space-y-2">
                {(['course', 'exam', 'goal'] as const).map(value => (
                  <Option
                    key={value}
                    icon={
                      value === 'course' ? (
                        <GraduationCap size={19} />
                      ) : value === 'exam' ? (
                        <BookOpen size={17} />
                      ) : (
                        <Target size={17} />
                      )
                    }
                    title={copy.intents[value]}
                    checked={intent === value}
                    disabled={!!busy}
                    onClick={() => setIntent(value)}
                  />
                ))}
              </div>
              <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
                <button className={textButton} onClick={() => setStep(1)} disabled={!!busy}>
                  {copy.back}
                </button>
                <button className={primary} disabled={!intent || !!busy} onClick={() => setStep(4)}>
                  {copy.continue}
                  <ArrowRight size={15} aria-hidden="true" />
                </button>
              </div>
            </>
          ) : null}

          {step === 4 ? (
            <>
              <StudioSectionHeading title={copy.start} />
              <ImportPrivacy workspace={activeWorkspaceId()} />
              {fileImport.input}
              <div className="mt-5 space-y-2">
                {intent === 'goal' ? (
                  <Option
                    icon={<Target size={17} />}
                    title={copy.goal}
                    disabled={firstStepBusy}
                    onClick={() => void finish('/courses?new=goal', true)}
                  />
                ) : null}
                <Option
                  icon={<BookOpen size={17} />}
                  title={fileImport.busy ? copy.importing : copy.import}
                  disabled={firstStepBusy}
                  onClick={() => {
                    setFinishFailed(false)
                    fileImport.openFilePicker()
                  }}
                />
                {fileImport.failure && (
                  <p role="alert" className="text-sm text-[var(--destructive)]">
                    {fileImport.failure.message}
                    {fileImport.failure.retryable && (
                      <button type="button" className={`ml-2 ${alertAction}`} disabled={firstStepBusy} onClick={fileImport.retry}>
                        {copy.retryImport}
                      </button>
                    )}
                  </p>
                )}
                <Option
                  icon={<FlaskConical size={17} />}
                  title={copy.sample}
                  disabled={firstStepBusy}
                  onClick={() => void finish('/studio#studio-samples', true)}
                />
              </div>
              <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
                <button className={textButton} onClick={() => setStep(3)} disabled={firstStepBusy}>
                  {copy.back}
                </button>
                <button
                  className={primary}
                  disabled={firstStepBusy}
                  onClick={() => void finish('/studio', true)}
                >
                  {busy === 'finish' ? copy.saving : copy.today}
                  <ArrowRight size={15} aria-hidden="true" />
                </button>
              </div>
            </>
          ) : null}

          {finishFailed ? (
            <p role="alert" className="mt-3 text-sm">
              {copy.finishFailed}
            </p>
          ) : null}
        </section>
      </StudioCard>
    </main>
  )
}
