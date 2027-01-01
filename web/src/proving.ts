import type { Way } from './deciding'

// What the page says when somebody comes back from the sign-in page and nothing was written. The words for each state come from the service (sign_in.py).

export type State = 'away' | 'proved' | 'done' | 'cancelled' | 'unreachable' | 'refused' | 'replaced' | 'too long' | 'late'
  | 'different person' | 'no time' | 'old sign-in' | 'personal' | 'weaker' | 'role gone' | 'no trail'

const LOOKS_AFTER = 'tell whoever looks after the app'

export function said(state: State, claims: string[], way: Way): string {
  const nothing = `Nothing was ${way.done}.`
  switch (state) {
    case 'different person': return `A different person signed in on the way. ${nothing} You are still signed in here as before.`
    case 'old sign-in': return `The sign-in service used your earlier sign-in and didn't ask you again. ${nothing} Try again, and ${LOOKS_AFTER} if it happens twice.`
    case 'no time': return `The sign-in service didn't say when you signed in, so it couldn't be checked that you just did. ${nothing} Its admin has to add auth_time to the ID token.`
    case 'personal': return `Your sign-in service adds ${claims.join(' and ')} to the proof. A proof is kept, so it may not say who you are. ${nothing} No proof was saved. `
      + 'Ask the service\'s admin to stop sending that claim to this app. In Keycloak it is the switch "Add to ID token" of a mapper in the app\'s client scopes. '
      + 'In Entra it is an optional claim under Token configuration of the app registration.'
    case 'weaker': return `That sign-in wasn't as strong as your organization asks for. ${nothing} Try again with the stronger way to sign in.`
    case 'role gone': return `The role you chose is no longer yours. ${nothing}`
    case 'unreachable': return `The sign-in service can't be reached. ${nothing} You can still read everything here and sign out. Try again when it answers.`
    case 'refused': return `The sign-in service's answer couldn't be trusted. ${nothing} The window you started the app from says why.`
    case 'replaced': return `You went to the sign-in page again from another window, and that took the place of this one. ${nothing}`
    case 'too long': return `The time for this check ran out while you were on the sign-in page. ${nothing}`
    case 'no trail': return `The audit trail can't be written, and nothing is signed without it. ${nothing} You can still read everything. Tell whoever looks after the app.`
    case 'late': return `Your proof wasn't used in time. ${nothing} A proof is good for one minute.`
    default: return `You came back without signing in. ${nothing}`
  }
}

/** They came back by themselves, so nothing went wrong. */
export const justCameBack = (state: State) => state === 'cancelled' || state === 'away'

/** Whether to check again from here, rather than from the form. */
export const ranOut = (state: State) => state === 'too long' || state === 'late'
