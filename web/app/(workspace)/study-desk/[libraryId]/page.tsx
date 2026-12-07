import { StudyDesk } from '@/features/study-desk/StudyDesk'

export default async function LibraryPage({
  params,
}: {
  params: Promise<{ libraryId: string }>
}) {
  const { libraryId } = await params
  // Next's standalone client navigation can retain the encoded segment in params.
  let id = libraryId
  if (!id.includes(':')) {
    try { id = decodeURIComponent(id) } catch { /* The API explains malformed IDs. */ }
  }
  return <StudyDesk libraryId={id} />
}
