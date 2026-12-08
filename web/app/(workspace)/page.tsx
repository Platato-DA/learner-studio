// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { redirect } from "next/navigation";

/**
 * The workspace root opens the studio; sessions retain `/chat` URLs.
 * `next.config.js` redirects `/` before routing, so this page is only a
 * fallback — it stays so links to `/` still resolve to a real page.
 */
export default function WorkspaceRootPage() {
  redirect("/studio");
}
