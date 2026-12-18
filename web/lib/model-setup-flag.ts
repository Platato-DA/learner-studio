/** Model setup v1 is the default; set the flag to 0/false to restore the old entry. */
export function modelSetupV1Enabled(): boolean {
  const raw = String(process.env.NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1 ?? '')
    .trim()
    .toLowerCase()
  return !['0', 'false', 'no', 'off'].includes(raw)
}
