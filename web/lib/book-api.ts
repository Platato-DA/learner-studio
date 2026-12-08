// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { apiFetch, apiUrl } from "@/lib/api";
import type { Book, BookDetail } from "@/lib/book-types";

const archivePath = "/api/dashboard/archived-books";

async function read<T>(path: string): Promise<T> {
  const response = await apiFetch(apiUrl(path), { cache: "no-store" });
  if (!response.ok) throw new Error(`Could not load saved book (${response.status})`);
  return await response.json() as T;
}

export const bookApi = {
  list: () => read<{ books: Book[]; can_create: false }>(archivePath),
  get: (bookId: string) => read<BookDetail>(`${archivePath}/${encodeURIComponent(bookId)}`),
};
