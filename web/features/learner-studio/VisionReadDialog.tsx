'use client'

import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { useSpaceCopy } from './space-copy'

export function awaitingVision(status: string, reason?: string) {
  return status === 'awaiting_vision' || (status === 'failed' && (reason === 'vision_consent_required' || reason === 'vision_model_required'))
}

export function needsVision(reason?: string) {
  return reason === 'vision_consent_required' || reason === 'vision_model_required' || reason === 'vision_read_failed'
}

export function VisionReadDialog({ filename, onConfirm, onCancel }: {
  filename?: string; onConfirm: () => void; onCancel: () => void
}) {
  const { copy } = useSpaceCopy()
  return <ConfirmDialog open={Boolean(filename)} title={copy('将照片发给视觉模型？', 'Send this photo to your vision model?')}
    confirmLabel={copy('发送并读取', 'Send and read')} onConfirm={onConfirm} onCancel={onCancel}>
    <p className="break-words">{copy(`所选视觉模型将收到「${filename ?? ''}」的完整图片以识别文字。`, `Your selected vision model will receive the full image “${filename ?? ''}” to read the text.`)}</p>
  </ConfirmDialog>
}
