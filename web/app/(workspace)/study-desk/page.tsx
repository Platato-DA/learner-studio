import { redirect } from 'next/navigation'
import { studyDeskIndexRedirect, studyDeskQueryString } from '@/lib/study-desk-routes'

export default async function StudyDeskPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  redirect(studyDeskIndexRedirect(studyDeskQueryString(await searchParams)))
}
