import { readingCollectionRoute } from "./learning-routes";
import {
  recoveryIdentityResolved,
  recoveryPrincipal,
  recoveryPrincipalEpoch,
} from "./recovery-principal";

// One client navigation, owned by the account that took the course action.
// A reload or a different tab starts with no pending text.
let pending: {
  text: string;
  destination: string;
  principal: string;
  epoch: number;
} | null = null;

function destinationKey(url: URL): string {
  return JSON.stringify([
    url.pathname.replace(/\/$/, ""),
    url.searchParams.get("dt_workspace") ?? url.searchParams.get("workspace") ?? "",
    url.searchParams.get("course")?.trim() ?? "",
  ]);
}

export function setPendingReadingHandoff(text: string, href: string): void {
  pending = null;
  const principal = recoveryPrincipal();
  if (!text.trim() || !principal || !recoveryIdentityResolved() || typeof window === "undefined") return;
  const url = new URL(href, window.location.origin);
  if (url.origin !== window.location.origin) return;

  pending = { text, destination: destinationKey(url), principal, epoch: recoveryPrincipalEpoch() };
}

function handoffAtCollection(collectionId: string) {
  if (!pending || typeof window === "undefined") return null;
  if (!recoveryIdentityResolved() || pending.principal !== recoveryPrincipal() || pending.epoch !== recoveryPrincipalEpoch()) {
    pending = null;
    return null;
  }

  const url = new URL(window.location.href);
  const currentPath = url.pathname.replace(/\/$/, "");
  if (currentPath !== readingCollectionRoute(collectionId, "")) return null;
  return destinationKey(url) === pending.destination ? pending : null;
}

export function hasPendingReadingHandoff(collectionId: string): boolean {
  return handoffAtCollection(collectionId) !== null;
}

export function takePendingReadingHandoff(collectionId: string): string {
  const handoff = handoffAtCollection(collectionId);
  if (!handoff) return "";
  pending = null;
  return handoff.text;
}
