// What the Sign in page says, for each reason that nobody is signed in. The words after /sign-in/ in the address come from the service (sign_in.py).

export type Why = 'out' | 'ended' | 'cancelled' | 'unreachable' | 'refused' | 'again' | 'no-trail'
/** The word the service gives with it, for somebody who signed in and has no role here. */
export const NO_ACCESS = 'no access'
export const BUTTON = 'Go to the sign-in page'

export const WHY: Record<Why, string[]> = {
  out: ['You are signed out. Sign in to see lineage.'],
  ended: ['Your session has ended.', 'That happens after a while without use, after a set number of hours, or when the app was started again. Sign in to go on where you were.'],
  cancelled: ['You came back without signing in.', 'Nothing was changed. Sign in when you are ready.'],
  unreachable: ["The sign-in service can't be reached.", 'Nobody can sign in until it answers. Check that it is running, then try again.'],
  refused: ["The sign-in service's answer couldn't be trusted, so nobody was signed in.", 'The window you started the app from says why. Try again, and tell whoever looks after the app if it happens twice.'],
  again: ['That sign-in was already used, took too long, or was replaced by a newer one.', 'Nobody was signed in. Start again here.'],
  'no-trail': ["The audit trail can't be written, so nobody can sign in now.", 'Whoever is signed in already can still read. Tell whoever looks after the app.'],
}
