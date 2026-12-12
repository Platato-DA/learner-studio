'use client'

import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { useSpaceCopy } from './space-copy'

export function awaitingVision(status: string, reason?: string) {
  return status === 'awaiting_vision' || (status === 'failed' && (reason === 'vision_consent_required' || reason === 'vision_model_required'))
}

export function needsVision(reason?: string) {
  return reason === 'vision_consent_required' || reason === 'vision_model_required' || reason === 'vision_read_failed'
}

export function VisionReadDialog({ filename, page, onConfirm, onCancel }: {
  filename?: string; page?: number; onConfirm: () => void; onCancel: () => void
}) {
  const { copy } = useSpaceCopy()
  return <ConfirmDialog open={Boolean(filename)} title={page ? copy('识别本页画面？', 'Read this page with vision?') : copy('将照片发给视觉模型？', 'Send this photo to your vision model?')}
    confirmLabel={copy('发送并读取', 'Send and read')} onConfirm={onConfirm} onCancel={onCancel}>
    {page ? <div className="space-y-2 break-words">
      <p>{copy(`「${filename}」第 ${page} 页`, `“${filename}” · Page ${page}`)}</p>
      <p>{copy('只将本页画面发送给所选视觉模型，识别文字、代码、公式和图表。图片已去除元数据，不含原文件名和其他页面。',
        'Only this page image goes to your selected vision model to read text, code, formulas and charts. Metadata, the original filename and other pages are excluded.')}</p>
      <p>{copy('结果保存在本机，供提问和学习时复用。', 'The result stays on this device for reuse in questions and study.')}</p>
    </div> : <p className="break-words">{copy(`所选视觉模型将收到「${filename ?? ''}」的完整图片以识别文字。`, `Your selected vision model will receive the full image “${filename ?? ''}” to read the text.`)}</p>}
  </ConfirmDialog>
}
