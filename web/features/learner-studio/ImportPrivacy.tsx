'use client'

import Link from 'next/link'
import { scopedUrl } from '@/lib/workspace-scope'
import { useSpaceCopy } from './space-copy'

export function ImportPrivacy({ workspace }: { workspace: string }) {
  const { copy } = useSpaceCopy()
  return <p className="basis-full text-xs leading-5 text-[var(--muted-foreground)]">
    {copy('原件保存在本机。提问或生成时，相关片段会发给你选择的模型。', 'Originals stay on this device. Questions and generation send relevant excerpts to your chosen model.')}
    {' '}<Link className="underline underline-offset-2" href={scopedUrl('/settings/data-migration', workspace)}>
      {copy('数据与隐私', 'Data & privacy')}
    </Link>
  </p>
}
