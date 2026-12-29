import { useEffect, useState } from 'react'

// Where you are is in the address after #, as a word and a short hash, so no table's name lands in the browser's history.
export interface Place { screen: 'coverage' | 'map' | 'table' | 'decisions'; id: string }

export const toMap = (id = '') => (id ? `#/map/${id}` : '#/map')
export const toTable = (id: string) => `#/table/${id}`
export const COVERAGE = '#/'
export const DECISIONS = '#/decisions'

function read(): Place {
  const [, screen, id = ''] = window.location.hash.split('/')
  return screen === 'map' || (screen === 'table' && id) ? { screen, id } : { screen: screen === 'decisions' ? screen : 'coverage', id: '' }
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
