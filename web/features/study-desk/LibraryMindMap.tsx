'use client'

import { useEffect, useState } from 'react'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { secondaryClass } from '@/features/learner-studio/shared'
import { OutputCitation } from './LibraryQuiz'
import type { LibraryCitation } from './api'
import type { MapNode } from './output-api'
import { readDeskState, writeDeskState } from './state'

export function LibraryMindMap({ tree, storageKey, openCitation, onQuestion }: {
  tree: MapNode; storageKey: string
  openCitation: (citation: LibraryCitation) => void; onQuestion: (text: string) => void
}) {
  const { copy } = useSpaceCopy()
  const [expanded, setExpanded] = useState(() => readDeskState<Record<string, boolean>>(storageKey, { root: true }))
  useEffect(() => writeDeskState(storageKey, expanded), [expanded, storageKey])

  function nodeView(node: MapNode, path: string) {
    const question = node.citation_status === 'ok' && node.citation ? node.question : undefined
    if (!node.children?.length && !node.citation && !question) {
      return <li className="break-words py-2 text-sm" key={path}>{node.title}</li>
    }
    return <li className="space-y-1" key={path}>
      <details open={expanded[path] === true} onToggle={event => {
        const open = event.currentTarget.open
        setExpanded(previous => Boolean(previous[path]) === open ? previous : { ...previous, [path]: open })
      }}>
        <summary className="min-h-11 cursor-pointer break-words py-2 text-sm font-medium">{node.title}</summary>
        <div className="space-y-2 border-l border-[var(--border)] pl-3">
          <div className="flex flex-wrap gap-2 empty:hidden">
            <OutputCitation reference={node} open={openCitation} />
            {question && <button type="button" className={secondaryClass} onClick={() => onQuestion(question)}>
              {copy('到本库追问', 'Ask in this library')}
            </button>}
          </div>
          {node.children?.length ? <ul>{node.children.map((child, index) => nodeView(child, `${path}.${index}`))}</ul> : null}
        </div>
      </details>
    </li>
  }

  return <ul className="p-4">{nodeView(tree, 'root')}</ul>
}
