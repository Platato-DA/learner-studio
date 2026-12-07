'use client'

import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Modal from '@/components/common/Modal'
import { useAppShell } from '@/context/AppShellContext'
import { primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { studyLibraryApi, studyRequest, type LibraryCitation, type LibraryNote, type LibraryNotebook, type LibrarySource, type LibraryView } from './api'
import { outputDate, readOutput, type OpenOutput, type OutputRow, type OutputSection } from './output-api'
import { CreateLibraryNote } from './CreateLibraryNote'
import { OutputActions } from './OutputActions'
import { outputMarkdown } from './output-markdown'
import { GenerateLibraryOutput } from './GenerateLibraryOutput'
import { LibraryQuiz } from './LibraryQuiz'
import { LibraryMindMap } from './LibraryMindMap'
import { LibraryNoteView } from './LibraryNotes'
import { WritingProjectsPanel } from './WritingProjectsPanel'

type NotesView = { records: (LibraryNote & { notebook: string | null })[]; unreadable: boolean; primaryId: string | null }

export function LibraryOutputs({ view, workspace, deviceKey, notesRevision, openCitation, onQuestion, selected, citing, refreshSources, refreshing, onSources }: {
  view: LibraryView; workspace: string; deviceKey: string; notesRevision: number
  openCitation: (citation: LibraryCitation) => void; onQuestion: (text: string) => void; selected: LibrarySource[]
  citing: boolean; refreshSources: () => Promise<void>; refreshing: boolean; onSources?: () => void
}) {
  const { copy } = useSpaceCopy()
  const { t } = useTranslation()
  const { language } = useAppShell()
  const [section, setSection] = useState<'notes' | OutputSection | 'writing'>('notes')
  const [opened, setOpened] = useState<OpenOutput | null>(null)
  const [notes, setNotes] = useState<NotesView | null>(null)
  const [openedNote, setOpenedNote] = useState<(LibraryNote & { notebook: string | null }) | null>(null)
  const [outputs, setOutputs] = useState<Partial<Record<OutputSection, OutputRow[]>>>({})
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [loadingOutput, setLoadingOutput] = useState('')
  const openRequest = useRef(0)
  const library = view.library.id
  const sources = view.sources
  const base = studyLibraryApi(library)
  useEffect(() => {
    if (notesRevision > 0) setSection('notes')
  }, [notesRevision])
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    if (section === 'notes') {
      setNotes(null)
      async function loadNotes() {
        const primary = await studyRequest<LibraryNotebook>(`${base}/notes`, workspace, undefined, controller.signal)
        const linked = new Set(sources.filter(row => row.kind === 'notebook' && row.qa_ready)
          .map(row => row.ref.notebook_id || row.ref_id))
        if (primary.notebook_id) linked.delete(primary.notebook_id)
        const related = await Promise.all(Array.from(linked, id => studyRequest<LibraryNotebook>(
          `${studyLibraryApi(`notebook:${id}`)}/notes`, workspace, undefined, controller.signal,
        )))
        return [primary, ...related]
      }
      void loadNotes()
        .then(notebooks => {
          if (controller.signal.aborted) return
          const records = notebooks.flatMap(notebook => notebook.records.map(row => ({ ...row, notebook: notebook.notebook_id })))
          setNotes({
            records: records.sort((left, right) => (right.created_at ?? 0) - (left.created_at ?? 0)),
            unreadable: notebooks.some(notebook => notebook.unreadable),
            primaryId: notebooks[0]?.notebook_id ?? null,
          })
        })
        .catch(error => { if (!controller.signal.aborted) setError(error.message) })
    } else if (section !== 'writing') {
      void studyRequest<Record<typeof section, OutputRow[]>>(`${base}/${section}`, workspace, undefined, controller.signal)
        .then(data => { if (!controller.signal.aborted) setOutputs(previous => ({ ...previous, [section]: data[section] })) })
        .catch(error => { if (!controller.signal.aborted) setError(error.message) })
    }
    return () => controller.abort()
  }, [base, notesRevision, retry, section, sources, workspace])

  async function openOutput(item: OutputRow, outputSection: OutputSection) {
    const request = ++openRequest.current
    setLoadingOutput(item.id)
    setError('')
    try {
      const next = await readOutput(library, workspace, outputSection, item.id)
      if (request === openRequest.current) setOpened(next)
    } catch (error) {
      if (request === openRequest.current) setError(error instanceof Error ? error.message : String(error))
    } finally {
      if (request === openRequest.current) setLoadingOutput('')
    }
  }

  const notebookLabels = new Map(sources.filter(row => row.kind === 'notebook')
    .map(row => [row.ref.notebook_id || row.ref_id, row.label]))
  const rows = section === 'quizzes' || section === 'mindmaps' ? outputs[section] : undefined
  const outputError = error || (section === 'notes' && notes?.unreadable
    ? copy('暂时无法读取笔记本。', 'The notebook is temporarily unreadable.') : '')
  return <div className="space-y-3 p-4">
    <h2 className="font-semibold">{copy('学习成果', 'Study outputs')}</h2>
    <div className="flex flex-wrap gap-2">
      {(['notes', 'quizzes', 'mindmaps', 'writing'] as const).map(key => <button key={key} type="button" className={section === key ? primaryClass : secondaryClass}
        aria-pressed={section === key} onClick={() => { openRequest.current += 1; setLoadingOutput(''); setSection(key) }}>
        {key === 'notes' ? copy('笔记', 'Notes') : key === 'quizzes' ? copy('测验', 'Quizzes') : key === 'mindmaps' ? copy('思维导图', 'Mind maps') : t('writingEntry.tab')}
      </button>)}
    </div>
    {selected.length === 0 && onSources && <button type="button" className={secondaryClass} onClick={onSources}>
      {copy('选择生成所用的资料', 'Select sources to generate outputs')}
    </button>}
    {section === 'notes' && <CreateLibraryNote library={library} workspace={workspace} selected={selected} refreshing={refreshing} onSaved={() => setRetry(value => value + 1)} />}
    {(['quizzes', 'mindmaps'] as const).map(outputSection => <div hidden={section !== outputSection} key={outputSection}>
      <GenerateLibraryOutput library={library} workspace={workspace} section={outputSection} selected={selected}
        refreshSources={refreshSources} refreshing={refreshing} onGenerated={output => {
          setOutputs(previous => ({
            ...previous,
            [outputSection]: [output, ...(previous[outputSection] ?? []).filter(row => row.id !== output.id)],
          }))
          setRetry(value => value + 1)
        }} />
    </div>)}
    <div hidden={section !== 'writing'}>
      <WritingProjectsPanel libraryId={library} selected={selected} active={section === 'writing'} />
    </div>
    {outputError && <div role="alert" className="space-y-2 text-sm"><p>{outputError}</p>
      <button className={secondaryClass} onClick={() => setRetry(value => value + 1)}>{copy('重试', 'Try again')}</button></div>}
    {section === 'writing' ? null :
      section === 'notes' ? notes?.records.length ? <ul className="divide-y divide-[var(--border)]">
      {notes.records.map(note => {
        const provenance = note.notebook && note.notebook !== notes.primaryId
          ? notebookLabels.get(note.notebook) || copy('关联笔记本', 'Linked notebook') : ''
        return <li key={`${note.notebook}:${note.id}`}><button type="button" className="min-h-11 break-words px-2 text-left text-sm underline underline-offset-4"
          onClick={() => setOpenedNote(note)}>{note.title || note.summary}
          {provenance && <span className="mt-0.5 block text-xs text-[var(--muted-foreground)] no-underline">{provenance}</span>}
        </button></li>
      })}
    </ul> : !outputError && (notes
      ? <p className="text-sm text-[var(--muted-foreground)]">{copy('本库暂无笔记。', 'No notes in this library.')}</p>
      : <p role="status">{copy('正在加载笔记…', 'Loading notes…')}</p>) :
      rows ? rows.length ? <ul className="divide-y divide-[var(--border)]">
        {rows.map(item => <li key={item.id}><button type="button" className="min-h-11 px-2 text-left text-sm underline underline-offset-4" disabled={!!loadingOutput}
          onClick={() => void openOutput(item, section)}>
          {section === 'quizzes' ? copy('测验', 'Quiz') : copy('思维导图', 'Mind map')} · {outputDate(item.created_at, language, copy('时间未知', 'Time unknown'))}
        </button></li>)}
      </ul> : <p className="text-sm text-[var(--muted-foreground)]">{section === 'quizzes' ? copy('本库暂无测验。', 'No quizzes in this library.') : copy('本库暂无思维导图。', 'No mind maps in this library.')}</p>
        : !error && <p role="status">{copy('正在加载成果…', 'Loading outputs…')}</p>}
    {openedNote && <LibraryNoteView note={openedNote} workspace={workspace} notebook={openedNote.notebook} onSaved={() => { setOpenedNote(null); setRetry(value => value + 1) }} citing={citing} onClose={() => setOpenedNote(null)} openCitation={openCitation} />}
    {opened && <Modal isOpen suspended={citing} title={opened.kind === 'mindmap' ? copy('思维导图', 'Mind map') : copy('测验', 'Quiz')} onClose={() => setOpened(null)}>
      <div className="px-4 pt-3"><OutputActions record={opened.kind === 'quiz' ? { kind: 'quiz', items: opened.quiz.items } : { kind: 'mindmap', tree: opened.map.tree }} text={outputMarkdown(opened)} title={opened.kind === 'quiz' ? copy('测验', 'Quiz') : opened.map.tree.title} /></div>
      {opened.kind === 'quiz' ? <LibraryQuiz quiz={opened.quiz} initialAttempts={opened.attempts} library={library}
        workspace={workspace} deviceKey={deviceKey} openCitation={openCitation} /> :
        <LibraryMindMap tree={opened.map.tree} storageKey={`${deviceKey}:map:${opened.map.id}`}
          openCitation={openCitation} onQuestion={text => { setOpened(null); onQuestion(text) }} />}
    </Modal>}
  </div>
}
