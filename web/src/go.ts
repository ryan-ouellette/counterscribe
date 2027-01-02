import { useEffect, useState } from 'react'
import type { Why } from './signingIn'

// Where you are is in the address after #, as a word and a short hash, so no table's name lands in the browser's history.
export interface Place { screen: 'coverage' | 'map' | 'table' | 'decisions' | 'descriptions' | 'together' | 'publish' | 'trail'; id: string }

export const toMap = (id = '') => (id ? `#/map/${id}` : '#/map')
export const toTable = (id: string) => `#/table/${id}`
export const COVERAGE = '#/'
export const DECISIONS = '#/decisions'
export const TRAIL = '#/trail'
export const PUBLISH = '#/publish'
export const DESCRIPTIONS = '#/descriptions'
export const toTogether = (model: string) => `#/together/${model}`
export const toDescription = (id: string) => `#/descriptions/${id}`

// The way back from the sign-in page, when nobody was signed in: why, and then the place that was wanted
const NOT_IN = /^#\/sign-in\/(cancelled|unreachable|refused|again|no-trail)(\/.*)$/
// The way back from proving who you are for one decision: the ID of what waits, and then the page it started from
const PROVING = /^#\/back\/([0-9a-f]{16})(\/.*)$/
/** Why the last visit to the sign-in page signed nobody in, when the address says so. */
export const whyNot = () => NOT_IN.exec(window.location.hash)?.[1] as Why | undefined
/** The screen to go to once somebody is signed in. */
export const wantedPlace = () => { const place = NOT_IN.exec(window.location.hash)?.[2] ?? PROVING.exec(window.location.hash)?.[2]; return place ? `#${place}` : window.location.hash || COVERAGE }
/** Just before the browser goes to the sign-in page: whoever comes back with the Back button didn't sign in. */
export const leaving = () => window.history.replaceState(null, '', `#/sign-in/cancelled${wantedPlace().slice(1)}`)
/** Somebody is signed in: the address says only where they are. */
export const arrived = () => { if (whyNot()) window.history.replaceState(null, '', wantedPlace()) }

/** Just before the browser goes to prove who somebody is: Back and the way back both find the same address. */
export const leavingToProve = (which: string) => window.history.replaceState(null, '', `#/back/${which}${wantedPlace().slice(1)}`)
/** The ID of what waited for a proof, when the address says so. It is given once, and the address then says only where they are. */
export function takeProving(): string {
  const which = PROVING.exec(window.location.hash)?.[1] ?? ''
  if (which) window.history.replaceState(null, '', wantedPlace())
  return which
}

function read(): Place {
  const [, screen, id = ''] = wantedPlace().split('/')
  return screen === 'map' || screen === 'descriptions' || ((screen === 'table' || screen === 'together') && id) ? { screen, id } : { screen: screen === 'decisions' || screen === 'trail' || screen === 'publish' ? screen : 'coverage', id: '' }
}

// A decision to sign again on its table's page. Never in the address, so neither Back nor a kept link opens a form again
let wanted = { page: '', decision: '' }
export function signAgain(table: string, decision: string): void {
  wanted = { page: toTable(table), decision }
  window.location.hash = wanted.page
}
/** What to sign again on this table's page. It is given once. */
export function takeWanted(table: string): string {
  const { page, decision } = wanted
  wanted = { page: '', decision: '' }
  return page === toTable(table) ? decision : ''
}

let moved = false
/** False until the first change of page: opening the app leaves the keyboard's place at the top. */
export const hasMoved = () => moved

export function usePlace(): Place {
  const [place, setPlace] = useState(read)
  useEffect(() => {
    const go = () => { moved = true; if (window.location.hash !== wanted.page) wanted = { page: '', decision: '' }; setPlace(read()) }
    window.addEventListener('hashchange', go)
    return () => window.removeEventListener('hashchange', go)
  }, [])
  return place
}
