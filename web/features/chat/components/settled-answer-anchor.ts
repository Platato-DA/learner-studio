export const CHAT_SCROLL_FADE = { top: 32, bottom: 40 } as const;
export const SETTLED_ANSWER_TOP_INSET = 56;

export type SettledAnswerGeometry = {
  answerTop: number;
  answerHeight: number;
  scrollHeight: number;
  clientHeight: number;
  failed: boolean;
};

export function settledAnswerScrollTop({
  answerTop, answerHeight, scrollHeight, clientHeight, failed,
}: SettledAnswerGeometry): number | null {
  const bottom = Math.max(0, scrollHeight - clientHeight);
  const readableTop = Math.max(0, answerTop - SETTLED_ANSWER_TOP_INSET);
  if (readableTop >= bottom) return null;
  if (!failed && answerHeight > clientHeight) return null;
  return readableTop;
}
