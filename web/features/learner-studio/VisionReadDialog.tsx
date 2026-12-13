'use client'

import { useEffect, useState, type ReactNode } from 'react'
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

// The server reads with the account's active model and falls back to the first
// configured one, so the confirmation names that same model rather than a
// generic "your vision model".
function wouldBeUsed(data: LLMOptionsResponse): LLMOption | null {
  const active = data.active
  return data.options.find(option => active
    && option.profile_id === active.profile_id && option.model_id === active.model_id)
    ?? data.options[0]
    ?? null
}

export function VisionReadDialog({ filename, page, onConfirm, onCancel }: {
  filename?: string; page?: number; onConfirm: () => void; onCancel: () => void
}) {
  const { copy } = useSpaceCopy()
  const [models, setModels] = useState<LLMOptionsResponse | null>(null)
  useEffect(() => {
    if (!filename) return
    let current = true
    listLLMOptions().then(result => { if (current) setModels(result) }, () => {})
    return () => { current = false }
  }, [filename])

  const candidate = models ? wouldBeUsed(models) : null
  let disclosure: ReactNode = null
  if (models && !candidate) {
    disclosure = <p role="note">
      {copy('还没有配置可读取图片的模型，目前不会发送任何内容。', 'No vision-capable model is configured, so nothing has been sent.')}
      {' '}<a className="underline" href={scopedUrl('/settings/multimodal')}>{copy('前往模型设置', 'Open model settings')}</a>
    </p>
  } else if (models && candidate && candidate.credential_configured === false) {
    const name = candidate.model_name || candidate.model
    disclosure = <p role="note">
      {copy(`当前模型「${name}」尚未连接，目前不会发送任何内容。`,
        `The current model “${name}” is not connected, so nothing has been sent.`)}
      {' '}<a className="underline" href={scopedUrl('/settings/multimodal')}>{copy('前往模型设置', 'Open model settings')}</a>
    </p>
  } else if (models && candidate && candidate.supports_vision !== true) {
    const name = candidate.model_name || candidate.model
    disclosure = <p role="note">
      {copy(`当前模型「${name}」不支持读取图片，目前不会发送任何内容。`,
        `The current model “${name}” cannot read images, so nothing has been sent.`)}
      {' '}<a className="underline" href={scopedUrl('/settings/multimodal')}>{copy('前往模型设置', 'Open model settings')}</a>
    </p>
  } else if (models && candidate) {
    const name = candidate.model_name || candidate.model
    const provider = candidate.provider_label || candidate.provider
    const nature = candidate.is_local === true
      ? copy('本地模型，图片不离开本机。', 'Local model — the image never leaves this device.')
      : candidate.is_local === false
        ? copy('云端模型，图片会发送到该服务商。', 'Cloud model — the image is sent to that provider.')
        : ''
    disclosure = <p>{copy(`将使用「${name}」· ${provider} 识别。${nature}`, `“${name}” · ${provider} will do the reading. ${nature}`)}</p>
  }

  return <ConfirmDialog open={Boolean(filename)} title={page ? copy('识别本页画面？', 'Read this page with vision?') : copy('将照片发给视觉模型？', 'Send this photo to your vision model?')}
    confirmLabel={copy('发送并读取', 'Send and read')} onConfirm={onConfirm} onCancel={onCancel}>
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
