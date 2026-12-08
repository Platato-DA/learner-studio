import { useSyncExternalStore } from "react";

function subscribeConnectivity(update: () => void) {
  window.addEventListener("online", update);
  window.addEventListener("offline", update);
  return () => {
    window.removeEventListener("online", update);
    window.removeEventListener("offline", update);
  };
}

export function useOnlineStatus() {
  return useSyncExternalStore(subscribeConnectivity, () => navigator.onLine, () => true);
}
