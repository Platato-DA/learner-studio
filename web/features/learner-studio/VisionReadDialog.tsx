'use client'

import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { listLLMOptions, type LLMOption, type LLMOptionsResponse } from '@/lib/llm-options'
import { scopedUrl } from '@/lib/workspace-scope'
import { useSpaceCopy } from './space-copy'

export function awaitingVision(status: string, reason?: string) {
  return status === 'awaiting_vision' || (status === 'failed' && (reason === 'vision_consent_required' || reason === 'vision_model_required'))
}

export function needsVision(reason?: string) {
  return reason === 'vision_consent_required' || reason === 'vision_model_required' || reason === 'vision_read_failed'
}

function wouldBeUsed(data: LLMOptionsResponse): LLMOption | null {
  const active = data.active
  if (!active) return data.options[0] ?? null
  return data.options.find(option => option.profile_id === active.profile_id
    && option.model_id === active.model_id) ?? null
}

type VisionReadProps = {
  filename?: string
  page?: number
  recipientChanged?: boolean
  onConfirm: (recipient: string) => void
  onCancel: () => void
}

export function VisionReadDialog(props: VisionReadProps) {
  // Mount a fresh disclosure for each original, including a reopened photo.
  if (!props.filename) return null
  return <VisionConfirmation key={JSON.stringify([props.filename, props.page])} {...props} />
}

function VisionConfirmation({ filename, page, recipientChanged, onConfirm, onCancel }: VisionReadProps) {
  const { copy } = useSpaceCopy()
  const cancelRef = useRef<HTMLButtonElement>(null)
  const [attempt, setAttempt] = useState(0)
  const [models, setModels] = useState<LLMOptionsResponse | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let current = true
    listLLMOptions({ force: true }).then(
      result => { if (current) setModels(result) },
      error => {
        if (!current) return
        if (error?.status === 403) setModels({ active: null, options: [], permission_denied: true })
        else setFailed(true)
      },
    )
    return () => { current = false }
  }, [attempt])

  const candidate = models ? wouldBeUsed(models) : null
  const settings = <a className="underline" href={scopedUrl('/settings/llm')}>{copy('前往模型设置', 'Open model settings')}</a>
  let recipient: string | undefined
  let disclosure: ReactNode
  if (failed) {
    disclosure = <p role="alert">
      {copy('无法加载模型信息，尚未发送图片。', 'Could not load model information. No image was sent.')}
      {' '}<button type="button" className="underline" onClick={() => {
        // Retry is removed during loading. Keep Enter on a safe control.
        cancelRef.current?.focus({ preventScroll: true })
        setFailed(false)
        setAttempt(value => value + 1)
      }}>{copy('重试', 'Retry')}</button>
    </p>
  } else if (!models) {
    disclosure = <p role="status">{copy('正在确认接收图片的模型…', 'Checking which model will receive the image…')}</p>
  } else if (models.permission_denied) {
    disclosure = <p role="note">
      {copy('当前账号无权使用模型读取图片，尚未发送。请联系管理员，或继续阅读原文。', 'This account cannot use a model to read images. Nothing was sent. Contact your administrator or keep reading.')}
    </p>
  } else if (!candidate) {
    disclosure = <p role="note">
      {copy('还没有配置可读取图片的模型，目前不会发送任何内容。普通文本模型不能代替视觉模型；你仍可继续阅读原文或示例。', 'No vision-capable model is configured, so nothing has been sent. A text-only model cannot replace a vision model; you can still read the original page or examples.')}
      {' '}{settings}
    </p>
  } else if (candidate.credential_configured !== true) {
    const name = candidate.model_name || candidate.model
    disclosure = <p role="note">
      {copy(`当前模型「${name}」尚未连接，目前不会发送任何内容。`,
        `The current model “${name}” is not connected, so nothing has been sent.`)}
      {' '}{settings}
    </p>
  } else if (candidate.supports_vision !== true) {
    const name = candidate.model_name || candidate.model
    disclosure = <p role="note">
      {copy(`当前模型「${name}」不支持读取图片，目前不会发送任何内容。可更换支持视觉的模型，或继续阅读原文；文本模型不能代替。`,
        `The current model “${name}” cannot read images, so nothing has been sent. Change to a vision-capable model or keep reading the original page; a text-only model cannot substitute.`)}
      {' '}{settings}
    </p>
  } else if (typeof candidate.is_local !== 'boolean' || !candidate.model?.trim()
    || !candidate.provider?.trim() || !candidate.profile_id || !candidate.model_id
    || !candidate.vision_recipient || !/^[0-9a-f]{64}$/.test(candidate.vision_recipient)) {
    disclosure = <p role="note">
      {copy('无法确认图片接收方，尚未发送图片。', 'The recipient could not be verified. No image was sent.')}
      {' '}{settings}
    </p>
  } else {
    recipient = candidate.vision_recipient
    const alias = candidate.model_name?.trim()
    const model = candidate.model.trim()
    const name = alias && alias !== model ? alias + ' (' + model + ')' : model
    const provider = candidate.provider_label || candidate.provider
    const nature = candidate.is_local
      ? copy('本地模型，图片将发送到本机回环地址。', 'Local model. The image goes to a loopback address on this device.')
      : copy('云端模型，图片会发送到该服务商。', 'Cloud model — the image is sent to that provider.')
    disclosure = <p>{copy(`将使用「${name}」· ${provider} 识别。${nature}`, `“${name}” · ${provider} will do the reading. ${nature}`)}</p>
  }

  return <ConfirmDialog open={Boolean(filename)} title={page ? copy('识别本页画面？', 'Read this page with vision?') : copy('将照片发给视觉模型？', 'Send this photo to your vision model?')}
    confirmLabel={copy('发送并读取', 'Send and read')} confirmDisabled={!recipient}
    cancelRef={cancelRef} onConfirm={() => { if (recipient) onConfirm(recipient) }} onCancel={onCancel}>
    {recipientChanged && <p role="alert">{copy('模型配置已更改，图片尚未发送。请重新确认接收方。', 'The model changed. No image was sent. Confirm the recipient again.')}</p>}
    {page ? <div className="space-y-2 break-words">
      <p>{copy(`「${filename}」第 ${page} 页`, `“${filename}” · Page ${page}`)}</p>
      <p>{copy('只将本页画面发送给所选视觉模型，识别文字、代码、公式和图表。图片已去除元数据，不含原文件名和其他页面。',
        'Only this page image goes to your selected vision model to read text, code, formulas and charts. Metadata, the original filename and other pages are excluded.')}</p>
      {disclosure}
      <p>{copy('结果保存在本机，供提问和学习时复用。', 'The result stays on this device for reuse in questions and study.')}</p>
    </div> : <div className="space-y-2 break-words">
      <p>{copy(`所选视觉模型将收到「${filename ?? ''}」的完整图片以识别文字。`, `Your selected vision model will receive the full image “${filename ?? ''}” to read the text.`)}</p>
      {disclosure}
    </div>}
  </ConfirmDialog>
}
