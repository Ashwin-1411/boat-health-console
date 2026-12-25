// Who is logged in, and what to do when the server's answer does not match the screen.

export type Who = { username: string; role: string };

/**
 * /auth/me failed. Only a 401 means "not logged in". Anything else (503 while the database
 * restarts, a network error, an nginx 502) is "cannot tell right now": keep the user's place
 * and try again, never throw them back to the login screen.
 */
export function outcomeOfFailure(status: number): "logged-out" | "unreachable" {
  return status === 401 ? "logged-out" : "unreachable";
}

/**
 * Compare the user the screen shows with the one the server says this browser is now.
 * Two tabs share one cookie, so another tab can change who "I" am. If the screen still
 * says "operator" while the server treats the cookie as a viewer, the buttons lie.
 */
export function sameUser(shown: Who, server: Who): boolean {
  return shown.username === server.username && shown.role === server.role;
}
