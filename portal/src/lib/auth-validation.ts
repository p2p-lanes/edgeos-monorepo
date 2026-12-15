// Client-side checks for the passwordless login form. They only decide whether
// a request is worth sending; the backend stays authoritative on both values.

// Same pattern zod's `z.email()` applied before, so the form accepts and
// rejects exactly the addresses it did.
const EMAIL_RE =
  /^(?!\.)(?!.*\.\.)([A-Za-z0-9_'+\-.]*)[A-Za-z0-9_+-]@([A-Za-z0-9][A-Za-z0-9-]*\.)+[A-Za-z]{2,}$/

const LOGIN_CODE_RE = /^\d{6}$/

export function isValidEmail(value: string): boolean {
  return EMAIL_RE.test(value)
}

export function isValidLoginCode(value: string): boolean {
  return LOGIN_CODE_RE.test(value)
}
