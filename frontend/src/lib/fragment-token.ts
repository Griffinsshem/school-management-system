// Tokens that arrive in a link after "#" (invitations, password resets).
//
// The part after "#" never leaves the browser, so the token is not written to
// any server's logs. On arrival it is removed from the address bar at once
// and kept in this tab's session storage, so a reload (or a detour via the
// login page) still works. It is sent to the API only in a JSON body.

// Fallback for when session storage is unavailable (for example some private
// windows): the token then survives only until the page is reloaded.
const inMemory = new Map<string, string>();

export function readFragmentToken(storageKey: string): string | null {
  const fromLink = new URLSearchParams(window.location.hash.slice(1)).get("token");
  if (fromLink) {
    window.history.replaceState(null, "", window.location.pathname);
    inMemory.set(storageKey, fromLink);
    try {
      window.sessionStorage.setItem(storageKey, fromLink);
    } catch {
      // Kept in memory only.
    }
    return fromLink;
  }
  try {
    return window.sessionStorage.getItem(storageKey) ?? inMemory.get(storageKey) ?? null;
  } catch {
    return inMemory.get(storageKey) ?? null;
  }
}

export function forgetFragmentToken(storageKey: string): void {
  inMemory.delete(storageKey);
  try {
    window.sessionStorage.removeItem(storageKey);
  } catch {
    // Nothing to remove.
  }
}
