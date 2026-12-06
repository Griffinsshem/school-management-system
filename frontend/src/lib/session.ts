// Leaving for the login page when the session has ended.

export function loginUrl(next: string): string {
  return `/login?next=${encodeURIComponent(next)}&expired=1`;
}

// Set while "Log out" is in progress (one tab, one page at a time).
let loggingOut = false;

export function startLoggingOut(): void {
  loggingOut = true;
}

export function cancelLoggingOut(): void {
  loggingOut = false;
}

// Where the person is now, to come back to after logging in again.
export function currentAddress(): string {
  return `${window.location.pathname}${window.location.search}`;
}

// Next.js keeps recently visited pages, hidden, in the browser tab so going
// back is instant. When a session ends, everything the previous person saw
// must go, so this loads the login page afresh instead.
export function goToLogin(next: string): void {
  // A request that was still on its way when the person clicked "Log out"
  // comes back 401 once the session has ended. That is not an expired
  // session: the logout itself decides where to go.
  if (loggingOut) {
    return;
  }
  window.location.replace(loginUrl(next));
}
