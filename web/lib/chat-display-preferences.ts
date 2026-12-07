import { useSyncExternalStore } from 'react'
import { browserStorage } from '@/shared/storage'

const KEY = 'learner-studio.chat.show-usage'
const CHANGED = 'learner-studio:chat-usage-changed'

function subscribe(listener: () => void) {
  const unsubscribe = browserStorage.subscribeRaw('local', event => {
    if (event.key === KEY || event.key === null) listener()
  })
  window.addEventListener(CHANGED, listener)
  return () => { unsubscribe(); window.removeEventListener(CHANGED, listener) }
}
export function useChatUsageVisible() {
  return useSyncExternalStore(subscribe, () => browserStorage.readRaw('local', KEY) === 'true', () => false)
}
export function setChatUsageVisible(show: boolean) {
  const saved = browserStorage.writeRaw('local', KEY, String(show))
  if (saved) window.dispatchEvent(new Event(CHANGED))
  return saved
}
