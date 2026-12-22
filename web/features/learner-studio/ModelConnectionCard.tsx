'use client'

import { ExternalLink, LoaderCircle, RotateCcw } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import Modal from '@/components/common/Modal'
import { RegistryModelIdField } from '@/components/settings/RegistryControls'
import { invalidateLLMOptionsCache } from '@/lib/llm-options'
import {
  connectStudyModel,
  savedSetupChoice,
  getModelSetup,
  getLocalStudyModels,
  modelSetupV1Enabled,
  testSavedStudyModel,
  testStudyModel,
  type ConnectionStatus,
  type ConnectStudyModelResult,
  type LocalSetupProvider,
  type ModelSetupConnection,
  type ModelSetupState,
  type SetupProvider,
} from '@/lib/model-connection-api'
import { modelConnectionCopy, modelVerificationLabel } from './model-connection-copy'
import { featuredSetupProviders, recommendedSetupModels } from './setup-copy'
import { useSpaceCopy } from './space-copy'

const inputClass =
  'block min-h-11 w-full rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)] disabled:opacity-60'
const primaryClass =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-[var(--primary)] px-5 py-2.5 text-sm font-semibold text-[var(--primary-foreground)] transition-opacity hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-50'
const secondaryClass =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-full border border-[var(--border)] px-4 py-2 text-sm font-medium hover:bg-[var(--muted)] disabled:opacity-50'
const textButtonClass =
  'inline-flex min-h-10 items-center rounded-sm px-1 text-sm font-medium text-[var(--muted-foreground)] underline-offset-4 hover:text-[var(--foreground)] hover:underline disabled:opacity-50'

export function normalizeEndpointKey(value: string): string {
  const raw = String(value || '').trim().replace(/\/+$/, '')
  if (!raw) return ''
  try {
    const parsed = new URL(raw)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return raw
    const path = parsed.pathname.replace(/\/+$/, '')
    return `${parsed.protocol}//${parsed.host}${path}`
  } catch {
    return raw
  }
}

function safeHost(value: string): string {
  try {
    return new URL(value).host
  } catch {
    return ''
  }
}

function providerDisplayLabel(provider: SetupProvider, zh: boolean): string {
  const featured = featuredSetupProviders[provider.binding]
  if (featured) return featured.label[zh ? 'zh' : 'en']
  if (provider.binding === 'custom') return zh ? '自定义（OpenAI 兼容）' : 'Custom (OpenAI-compatible)'
  return provider.label || provider.binding
}

function savedLabel(
  connection: ModelSetupConnection,
  index: number,
  total: number,
  zh: boolean
): string {
  const parts: string[] = [connection.name || connection.provider_label || connection.provider]
  const model = connection.models[0]?.model
  const host = safeHost(connection.base_url)
  if (model) parts.push(model)
  else if (host) parts.push(host)
  if (total > 1) parts.push(`#${index + 1}`)
  const verification = modelVerificationLabel(connection.verification, zh)
  parts.push(verification)
  return parts.join(' · ')
}

// A disabled submit button can leave focus on the document, outside the
// dialog's Escape and Tab handlers. Do not steal focus from another control.
function focusDialogError(node: HTMLDivElement | null) {
  if (document.activeElement === document.body && node?.closest('[role="dialog"]')) node.focus()
}

export type ModelConnectionCardProps = {
  initialBinding?: string
  onConnected?: (result: ConnectStudyModelResult, state: ModelSetupState) => void | Promise<void>
  onClose?: () => void
}

export function ModelConnectionCard({
  initialBinding,
  onConnected,
  onClose,
}: ModelConnectionCardProps) {
  const { copy: spaceCopy, language } = useSpaceCopy()
  const zh = language === 'zh'
  const copy = modelConnectionCopy(zh)
  const headingId = useId()
  const advancedId = useId()

  const [attempt, setAttempt] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadFailed, setLoadFailed] = useState(false)
  const [state, setState] = useState<ModelSetupState | null>(null)
  const [provider, setProvider] = useState<SetupProvider | null>(null)
  const [model, setModel] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [localTools, setLocalTools] = useState(false)
  const [localModels, setLocalModels] = useState<Record<LocalSetupProvider, string[]> | null>(null)
  const [savedChoice, setSavedChoice] = useState<string | 'new' | null>(null)
  const [advanced, setAdvanced] = useState(false)
  const [status, setStatus] = useState<ConnectionStatus | null>(null)
  const [phase, setPhase] = useState<'form' | 'save_failed' | 'connected'>('form')
  const [saveFailure, setSaveFailure] = useState<'save' | 'readback'>('save')
  const [busy, setBusy] = useState<'testing' | 'saving' | 'scan' | null>(null)
  const alive = useRef(true)
  const inFlight = useRef<'testing' | 'saving' | null>(null)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setLoadFailed(false)
    void getModelSetup(controller.signal)
      .then(next => {
        if (controller.signal.aborted || !alive.current) return
        setState(next)
        setLoading(false)
        const providers = next.providers ?? []
        if (!providers.length) return
        const wanted =
          (initialBinding && providers.find(option => option.binding === initialBinding)) ||
          (next.active && providers.find(option => option.binding === next.active?.provider)) ||
          providers.find(option => option.binding === 'deepseek') ||
          providers.find(option => option.binding in featuredSetupProviders) ||
          providers[0]
        if (wanted) applyProvider(wanted, next)
      })
      .catch(() => {
        if (controller.signal.aborted || !alive.current) return
        setLoading(false)
        setLoadFailed(true)
      })
    return () => controller.abort()
    // applyProvider is intentionally only called from this load and event handlers.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt, initialBinding])

  function applyProvider(
    nextProvider: SetupProvider,
    modelState: ModelSetupState | null = state,
  ) {
    setProvider(nextProvider)
    setApiKey('')
    setLocalTools(false)
    setStatus(null)
    setPhase('form')
    setAdvanced(false)
    setLocalModels(null)
    const { saved, base, model } = savedSetupChoice(modelState, nextProvider)
    setBaseUrl(base)
    setSavedChoice(saved?.id ?? 'new')
    setModel(model ?? recommendedSetupModels[nextProvider.binding]?.[0] ?? '')
  }

  function resetOutcome() {
    setStatus(null)
    setPhase('form')
  }

  const effectiveBase = provider
    ? provider.binding === 'custom'
      ? baseUrl
      : provider.base_url
    : ''
  const endpointKey = normalizeEndpointKey(effectiveBase)
  const matchingSaved = (state?.connections ?? []).filter(
    item =>
      provider !== null &&
      item.provider === provider.binding &&
      item.api_format === (provider.api_format || 'openai_chat') &&
      endpointKey !== '' &&
      normalizeEndpointKey(item.base_url) === endpointKey
  )
  const selectedSaved: ModelSetupConnection | null =
    matchingSaved.find(item => item.id === savedChoice) ?? null
  const usingSaved = selectedSaved !== null
  const links = provider ? featuredSetupProviders[provider.binding] : undefined
  const installed = provider?.local ? localModels?.[provider.binding as LocalSetupProvider] : undefined
  const modelOptions = provider?.local
    ? (installed ?? [])
    : provider
      ? Array.from(
          new Set([
            ...(usingSaved ? selectedSaved.models.map(item => item.model) : []),
            ...(recommendedSetupModels[provider.binding] ?? []),
          ])
        )
      : []
  const providerRequiresAddress = provider?.binding === 'custom'
  const addressMissing = providerRequiresAddress && !effectiveBase.trim()
  const canTest =
    !!provider &&
    !!model.trim() &&
    !addressMissing &&
    ((usingSaved && (selectedSaved.credential_configured || selectedSaved.local)) ||
      provider.local ||
      !!apiKey.trim()) &&
    (!busy || busy !== 'testing' && busy !== 'saving') &&
    !loading &&
    !loadFailed &&
    phase !== 'save_failed'

  function chooseSaved(connection: ModelSetupConnection) {
    setSavedChoice(connection.id)
    setApiKey('')
    setModel(connection.models[0]?.model ?? recommendedSetupModels[provider?.binding ?? '']?.[0] ?? '')
    resetOutcome()
  }

  function chooseNewKey() {
    setSavedChoice('new')
    setApiKey('')
    resetOutcome()
  }

  function changeBaseUrl(value: string) {
    setBaseUrl(value)
    setApiKey('')
    setSavedChoice('new')
    resetOutcome()
  }

  async function scanLocalModels() {
    setBusy('scan')
    try {
      const next = await getLocalStudyModels()
      if (alive.current) setLocalModels(next)
    } catch {
      if (alive.current) setLocalModels({ ollama: [], lm_studio: [] })
    } finally {
      if (alive.current) setBusy(null)
    }
  }

  async function runTest(): Promise<boolean> {
    if (!provider) return false
    const trimmedModel = model.trim()
    const saved = selectedSaved
    try {
      let checked: { status: ConnectionStatus }
      if (saved) {
        checked = await testSavedStudyModel({
          provider,
          model: trimmedModel,
          baseUrl: saved.base_url,
          connectionId: saved.connection_id ?? undefined,
          profileId: saved.connection_id ? undefined : saved.profile_id ?? undefined,
          recordStatus: false,
        })
      } else {
        const requestProvider: SetupProvider = {
          ...provider,
          base_url: provider.binding === 'custom' ? baseUrl.trim() : provider.base_url,
        }
        checked = await testStudyModel(requestProvider, trimmedModel, apiKey.trim())
      }
      if (!alive.current) return false
      if (checked.status !== 'connected') {
        setStatus(checked.status)
        return false
      }
      setStatus(null)
      return true
    } catch {
      if (alive.current) setStatus('failed')
      return false
    }
  }

  async function saveConnection() {
    if (!provider) return false
    const trimmedModel = model.trim()
    const saved = selectedSaved
    const requestProvider: SetupProvider = {
      ...provider,
      base_url: provider.binding === 'custom' ? baseUrl.trim() : provider.base_url,
    }
    try {
      const result = await connectStudyModel({
        provider: requestProvider,
        model: trimmedModel,
        apiKey: saved ? undefined : apiKey.trim(),
        baseUrl: requestProvider.base_url,
        connectionId: saved?.connection_id ?? undefined,
        profileId: saved && !saved.connection_id ? saved.profile_id ?? undefined : undefined,
        localTools: provider.local ? localTools : undefined,
        tested: true,
      })
      if (!alive.current) return false
      let fresh: ModelSetupState
      try {
        fresh = await getModelSetup()
      } catch {
        if (alive.current) {
          setSaveFailure('save')
          setPhase('save_failed')
          setBusy(null)
          inFlight.current = null
        }
        return false
      }
      if (!alive.current) return false
      const active = fresh.active
      if (
        !fresh.can_configure ||
        !active ||
        active.profile_id !== result.profile_id ||
        active.model_id !== result.model_id ||
        active.provider !== provider.binding ||
        active.model !== trimmedModel ||
        active.verification !== 'verified' ||
        !active.credential_configured
      ) {
        setSaveFailure('readback')
        setPhase('save_failed')
        setBusy(null)
        inFlight.current = null
        return false
      }
      invalidateLLMOptionsCache()
      setApiKey('')
      setState(fresh)
      setPhase('connected')
      setBusy(null)
      inFlight.current = null
      await onConnected?.(result, fresh)
      return true
    } catch {
      if (!alive.current) return false
      setSaveFailure('save')
      setPhase('save_failed')
      setBusy(null)
      inFlight.current = null
      return false
    }
  }

  async function testAndConnect() {
    if (!canTest || inFlight.current) return
    inFlight.current = 'testing'
    setBusy('testing')
    setStatus(null)
    const passed = await runTest()
    if (!alive.current) {
      inFlight.current = null
      return
    }
    if (!passed) {
      setBusy(null)
      inFlight.current = null
      return
    }
    inFlight.current = 'saving'
    setBusy('saving')
    await saveConnection()
  }

  async function retrySave() {
    if (inFlight.current || busy) return
    inFlight.current = 'saving'
    setBusy('saving')
    await saveConnection()
  }

  function edit<T>(setter: (value: T) => void) {
    return (value: T) => {
      setter(value)
      setStatus(null)
      if (phase === 'save_failed') setPhase('form')
      setSaveFailure('save')
    }
  }

  if (loading) {
    return (
      <div className="space-y-3 px-4 py-4 text-sm text-[var(--muted-foreground)]" data-model-connection-card="">
        <p role="status">{copy.loading}</p>
        {onClose ? (
          <button type="button" className={secondaryClass} onClick={onClose}>
            {copy.notNow}
          </button>
        ) : null}
      </div>
    )
  }

  if (loadFailed || !state) {
    return (
      <div className="space-y-3 px-4 py-4" data-model-connection-card="">
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {copy.loadFailed}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={secondaryClass}
            onClick={() => {
              setAttempt(value => value + 1)
            }}
          >
            <RotateCcw size={15} aria-hidden />
            {copy.retry}
          </button>
          {onClose ? (
            <button type="button" className={textButtonClass} onClick={onClose}>
              {copy.notNow}
            </button>
          ) : null}
        </div>
      </div>
    )
  }

  if (!state.enabled) {
    return (
      <div className="space-y-3 px-4 py-4" data-model-connection-card="">
        <p role="alert" className="text-sm">
          {copy.loadFailed}
        </p>
        {onClose ? (
          <button type="button" className={secondaryClass} onClick={onClose}>
            {copy.notNow}
          </button>
        ) : null}
      </div>
    )
  }

  if (!state.can_configure || state.status === 'permission_denied') {
    return (
      <div className="space-y-3 px-4 py-4" data-model-connection-card="">
        <p role="note" className="text-sm leading-6 text-[var(--muted-foreground)]">
          {state.offline_trial
            ? zh ? '离线试用不接收密钥。可以继续阅读和练习。' : 'Offline trials do not accept API keys. You can keep reading and practising.'
            : copy.permissionDenied}
        </p>
        {onClose ? (
          <button type="button" className={secondaryClass} onClick={onClose}>
            {copy.notNow}
          </button>
        ) : null}
      </div>
    )
  }

  if (!state.providers.length || !provider) {
    return (
      <div className="space-y-3 px-4 py-4" data-model-connection-card="">
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {copy.noProviders}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={secondaryClass} onClick={() => setAttempt(value => value + 1)}>
            {copy.retry}
          </button>
          {onClose ? (
            <button type="button" className={textButtonClass} onClick={onClose}>
              {copy.notNow}
            </button>
          ) : null}
        </div>
      </div>
    )
  }

  const featuredProviders = Object.keys(featuredSetupProviders).flatMap(binding =>
    state.providers.filter(option => option.binding === binding)
  )
  const otherProviders = state.providers.filter(
    option =>
      !option.local &&
      option.binding !== 'custom' &&
      !(option.binding in featuredSetupProviders)
  )
  const localProviders = state.providers.filter(option => option.local)
  const customProvider = state.providers.find(option => option.binding === 'custom')
  const disabled = !!busy
  const errorStatus = status && status !== 'connected' ? status : null

  return (
    <div className="space-y-4 px-4 py-4 sm:px-5" data-model-connection-card="">
      <p className="text-sm leading-6 text-[var(--muted-foreground)]">{copy.description}</p>

      <div className="space-y-1.5">
        <label className="block space-y-1.5 text-sm font-medium" htmlFor={`${headingId}-provider`}>
          {copy.provider}
        </label>
        <select
          id={`${headingId}-provider`}
          data-autofocus="true"
          className={inputClass}
          value={provider.binding}
          disabled={disabled}
          onChange={event => {
            const next = state.providers.find(option => option.binding === event.target.value)
            if (next) applyProvider(next)
          }}
        >
          {featuredProviders.length > 0 ? (
            <optgroup label={zh ? '常用服务商' : 'Common providers'}>
              {featuredProviders.map(option => (
                <option key={option.binding} value={option.binding}>
                  {providerDisplayLabel(option, zh)}
                </option>
              ))}
            </optgroup>
          ) : null}
          {otherProviders.length > 0 ? (
            <optgroup label={zh ? '更多服务商' : 'More providers'}>
              {otherProviders.map(option => (
                <option key={option.binding} value={option.binding}>
                  {providerDisplayLabel(option, zh)}
                </option>
              ))}
            </optgroup>
          ) : null}
          {localProviders.length > 0 ? (
            <optgroup label={zh ? '本地模型' : 'Local models'}>
              {localProviders.map(option => (
                <option key={option.binding} value={option.binding}>
                  {providerDisplayLabel(option, zh)}
                </option>
              ))}
            </optgroup>
          ) : null}
          {customProvider ? (
            <optgroup label={zh ? '自定义' : 'Custom'}>
              <option value={customProvider.binding}>
                {providerDisplayLabel(customProvider, zh)}
              </option>
            </optgroup>
          ) : null}
        </select>
      </div>

      {links ? (
        <a
          className={secondaryClass}
          href={links.key}
          target="_blank"
          rel="noreferrer"
        >
          {copy.getKey}
          <ExternalLink size={13} aria-hidden />
        </a>
      ) : null}

      {providerRequiresAddress ? (
        <div className="space-y-1.5">
          <label className="block space-y-1.5 text-sm font-medium">
            {copy.baseUrl}
            <input
              type="url"
              inputMode="url"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              placeholder={copy.baseUrlPlaceholder}
              className={inputClass}
              value={baseUrl}
              disabled={disabled}
              onChange={event => changeBaseUrl(event.target.value)}
            />
          </label>
          <p className="text-xs leading-5 text-[var(--muted-foreground)]">{copy.baseUrlHint}</p>
        </div>
      ) : null}

      {matchingSaved.length > 0 ? (
        <fieldset className="space-y-2 rounded-xl border border-[var(--border)] p-3">
          <legend className="px-1 text-sm font-medium">{copy.savedConnections}</legend>
          {matchingSaved.map((connection, index) => (
            <label
              key={connection.id}
              className="flex min-h-9 cursor-pointer items-start gap-2 text-sm"
            >
              <input
                type="radio"
                name={`saved-${headingId}`}
                className="mt-1 size-4 accent-[var(--primary)]"
                checked={selectedSaved?.id === connection.id}
                disabled={disabled}
                onChange={() => chooseSaved(connection)}
              />
              <span className="break-words">
                {copy.useSaved(savedLabel(connection, index, matchingSaved.length, zh))}
              </span>
            </label>
          ))}
          <label className="flex min-h-9 cursor-pointer items-start gap-2 text-sm">
            <input
              type="radio"
              name={`saved-${headingId}`}
              className="mt-1 size-4 accent-[var(--primary)]"
              checked={savedChoice === 'new' || selectedSaved === null}
              disabled={disabled}
              onChange={chooseNewKey}
            />
            <span>{copy.useNewKey}</span>
          </label>
        </fieldset>
      ) : null}

      {usingSaved ? (
        <div className="space-y-1">
          <p className="text-xs leading-5 text-[var(--muted-foreground)]">{copy.savedKeyHidden}</p>
          {!selectedSaved.credential_configured && !selectedSaved.local ? (
            <p role="alert" className="text-xs leading-5 text-[var(--destructive)]">
              {copy.savedMissingKey}
            </p>
          ) : null}
        </div>
      ) : provider.local ? (
        <div className="space-y-1.5">
          <label className="block space-y-1.5 text-sm font-medium">
            {copy.optionalKeyLabel}
            <input
              type="password"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              className={inputClass}
              value={apiKey}
              disabled={disabled}
              onChange={event => edit(setApiKey)(event.target.value)}
            />
          </label>
          <p className="text-xs leading-5 text-[var(--muted-foreground)]">{copy.noKeyNeeded}</p>
        </div>
      ) : (
        <div className="space-y-1.5">
          <label className="block space-y-1.5 text-sm font-medium">
            {copy.keyLabel}
            <input
              type="password"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              className={inputClass}
              value={apiKey}
              disabled={disabled}
              onChange={event => edit(setApiKey)(event.target.value)}
            />
          </label>
        </div>
      )}

      <div className="space-y-1.5">
        <RegistryModelIdField
          label={copy.model}
          value={model}
          options={modelOptions}
          placeholder={modelOptions[0] ?? ''}
          disabled={disabled}
          onChange={edit(setModel)}
        />
        <p className="text-xs leading-5 text-[var(--muted-foreground)]">{provider.binding === 'custom' && !model.trim() ? copy.customModelHint : copy.modelHint}</p>
      </div>

      <div className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/35 p-3 text-xs leading-5 text-[var(--muted-foreground)]">
        <p>{provider.local ? copy.localCostNotice : copy.costNotice}</p>
      </div>

      <div>
        <button
          type="button"
          className={textButtonClass}
          aria-expanded={advanced}
          aria-controls={advancedId}
          disabled={disabled}
          onClick={() => setAdvanced(value => !value)}
        >
          {advanced ? copy.hideAdvanced : copy.advanced}
        </button>
        {advanced ? (
          <div id={advancedId} className="mt-2 space-y-3 rounded-xl border border-[var(--border)] p-3 text-xs leading-5">
            {provider.binding === 'custom' ? (
              <p className="text-[var(--muted-foreground)]">
                {zh
                  ? '自定义接口地址已在上方填写。修改域名不会沿用旧密钥。'
                  : 'The custom endpoint is filled in above. Changing the domain does not reuse an old key.'}
              </p>
            ) : (
              <div className="space-y-1">
                <p className="font-medium">{copy.officialAddress}</p>
                <code className="block break-all rounded-lg bg-[var(--muted)]/50 px-2 py-1.5 text-[var(--foreground)]">
                  {provider.base_url}
                </code>
                <p className="text-[var(--muted-foreground)]">{copy.officialAddressHint}</p>
              </div>
            )}
            {provider.local ? (
              <>
                <button
                  type="button"
                  className={secondaryClass}
                  disabled={disabled}
                  onClick={() => void scanLocalModels()}
                >
                  {busy === 'scan' ? copy.scanning : copy.scan}
                </button>
                {localModels && !installed?.length ? (
                  <p role="status" className="text-[var(--muted-foreground)]">
                    {spaceCopy(
                      '没有列出模型。请启动本地模型服务后重试。',
                      'No models were listed. Start your local server and try again.'
                    )}
                  </p>
                ) : null}
                <label className="flex items-center gap-2 text-sm font-medium">
                  <input
                    type="checkbox"
                    className="size-4 accent-[var(--primary)]"
                    checked={localTools}
                    disabled={!model.trim() || disabled}
                    onChange={event => edit(setLocalTools)(event.target.checked)}
                  />
                  {copy.localTools}
                </label>
              </>
            ) : null}
          </div>
        ) : null}
      </div>

      {errorStatus ? (
        <div
          role="alert"
          ref={focusDialogError}
          tabIndex={-1}
          data-connection-status={errorStatus}
          className="rounded-xl border border-red-200 bg-red-50/70 p-3.5 text-sm dark:border-red-900 dark:bg-red-950/40"
        >
          <p className="font-medium">{copy.testFailed}</p>
          <p className="mt-1 leading-6">{copy.statuses[errorStatus] ?? copy.statuses.failed}</p>
        </div>
      ) : null}

      {phase === 'save_failed' ? (
        <div role="alert" tabIndex={-1} ref={focusDialogError} data-model-save-failed="">
          <p className="text-sm">
            {saveFailure === 'readback' ? copy.readbackFailed : copy.saveFailed}
          </p>
        </div>
      ) : null}

      {phase === 'connected' ? (
        <p role="status" className="text-sm font-medium">
          {copy.connected}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 pt-1">
        {phase === 'save_failed' ? (
          <button
            type="button"
            className={primaryClass}
            disabled={!!busy}
            onClick={() => void retrySave()}
          >
            {busy === 'saving' ? (
              <LoaderCircle size={15} className="animate-spin" aria-hidden />
            ) : null}
            {busy === 'saving' ? copy.saving : copy.retrySave}
          </button>
        ) : phase !== 'connected' ? (
          <button
            type="button"
            className={primaryClass}
            disabled={!canTest}
            aria-busy={busy === 'testing' || busy === 'saving' ? true : undefined}
            onClick={() => void testAndConnect()}
          >
            {busy === 'testing' || busy === 'saving' ? (
              <LoaderCircle size={15} className="animate-spin" aria-hidden />
            ) : null}
            {busy === 'testing'
              ? copy.testing
              : busy === 'saving'
                ? copy.saving
                : copy.testAndConnect}
          </button>
        ) : null}
        {onClose ? (
          <button type="button" className={secondaryClass} onClick={onClose}>
            {copy.notNow}
          </button>
        ) : null}
      </div>
    </div>
  )
}


export function ModelConnectionDialog({
  open,
  onClose,
  onConnected,
  initialBinding,
}: {
  open: boolean
  onClose: () => void
  onConnected?: (result: ConnectStudyModelResult, state: ModelSetupState) => void | Promise<void>
  initialBinding?: string
}) {
  const { language } = useSpaceCopy()
  const copy = modelConnectionCopy(language === 'zh')
  if (!modelSetupV1Enabled()) return null
  return (
    <Modal
      isOpen={open}
      onClose={onClose}
      title={copy.title}
      width="lg"
      closeOnEscape
      closeOnBackdrop
    >
      {open ? (
        <div data-model-connection-dialog="">
          <ModelConnectionCard
            initialBinding={initialBinding}
            onConnected={onConnected}
            onClose={onClose}
          />
        </div>
      ) : null}
    </Modal>
  )
}
