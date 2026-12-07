// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
/** Prevent a turn from using the previous language while its new setting saves. */
export async function waitForReplyLanguageSave(pending: Promise<void>): Promise<boolean> {
  try {
    await pending;
    return true;
  } catch {
    return false;
  }
}
