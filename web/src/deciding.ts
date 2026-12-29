import { useEffect, useRef, useState } from 'react'
import { asProblem, ask, send, type Again, type Confirm, type Decision, type Draft, type Looked, type Review, type Signed, type TablePage, type Written } from './api'
import { upper } from './parts'

// From a form to the ledger: check it, show what it changes, then write it. Signing and withdrawing go through the same steps, and only one is
// open on a page at a time. The service checks everything again, and it alone decides.

const REVIEWS = '/api/lineage/reviews'

/** again: whether Sign again opened it. Changing one that is in use starts from its old answers too. */
type Old = Again & { again: boolean }
/** What someone wrote and hasn't signed. open: the kind of decision being made, or the card a decision is being withdrawn on. */
export interface Forms { open: string; drafts: Record<string, Draft>; old: Record<string, Old>; reasons: Record<string, string> }
export const NOTHING_WRITTEN: Forms = { open: '', drafts: {}, old: {}, reasons: {} }

const TAKING = 'withdraw/'
/** A decision can be in two groups of one list, so a card is known by its group as well. */
export const cardOf = (group: string, decision: string) => `${TAKING}${group}/${decision}`

export type Problems = Review['problems']
export type Step =
  | { is: 'form'; problems: Problems; said: string; old?: boolean } // old: the problems are about what was signed before, not about what was typed
  | { is: 'confirm'; confirm: Confirm; said: string }
  | { is: 'stopped'; said: string }              // nothing was written, and it can be checked again
  | { is: 'unknown'; token: string; looking: boolean; forgotten: boolean }

const FORM: Step = { is: 'form', problems: [], said: '' }

export interface Way { path: string; done: 'signed' | 'withdrawn'; verb: string; button: string; doing: string; tick: string }
export const SIGNING: Way = { path: '/api/lineage/sign', done: 'signed', verb: 'sign', button: 'Sign', doing: 'Signing', tick: 'I have checked this, and I am signing it.' }
export const WITHDRAWING: Way = { path: '/api/lineage/withdraw', done: 'withdrawn', verb: 'withdraw', button: 'Withdraw', doing: 'Withdrawing', tick: 'I have checked this, and I am withdrawing it.' }

const stopped = (way: Way): Record<string, string> => ({
  used: `This check was already used. Nothing more was ${way.done}.`,
  'not confirmed': `Nothing was ${way.done}. The box wasn't ticked, or the name wasn't the right one.`,
  busy: `Nothing was ${way.done}. Another program was writing to the ledger.`,
  refused: `Nothing was ${way.done}. The ledger refused it.`,
})

interface Asked { t?: TablePage; forms: Forms; setForms: (f: Forms) => void; started: () => void; done: (way: Way, decision: string) => void }
export type Deciding = ReturnType<typeof useDeciding>

/** t: the table whose page this is, or none on the Decisions screen, where nothing is signed. */
export function useDeciding({ t, forms, setForms, started, done }: Asked) {
  const [step, setStep] = useState<Step>(FORM)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const [asTheyAre, setAsTheyAre] = useState<Signed[]>([]) // each check brings them, and they are newer than the page around the form
  const sending = useRef(false)
  const here = useRef(true)
  // The keyboard's place follows what a person pressed. It never moves because the page was read again.
  const [moves, setMoves] = useState(0)
  useEffect(() => { here.current = true; return () => { here.current = false } }, [])

  const action = t?.actions.find((a) => a.kind === forms.open && a.ready)
  const card = forms.open.startsWith(TAKING) ? forms.open : ''
  const taking = card.split('/').at(-1)!         // the decision being withdrawn
  const way = card ? WITHDRAWING : SIGNING
  const kept = action && forms.drafts[action.kind]
  const places = action?.places ?? []
  const place = places.find((p) => p.id === kept?.place)?.id ?? places[0]?.id ?? ''
  const draft: Draft = { sources: [], words: '', source_kind: '', team: '', until: '', ...kept, place }
  const reason = forms.reasons[taking] ?? ''

  const go = (to: Step) => { setStep(to); setMoves((n) => n + 1) }
  const shown = ({ problems, confirm, decisions }: Review, said = '') => {
    setAsTheyAre(decisions)
    go(confirm ? { is: 'confirm', confirm, said } : { is: 'form', problems, said })
  }
  const corrected = (fields: object) => setStep((s) => (s.is === 'form' ? { ...s, problems: s.problems.filter((p) => !(p.field in fields)) } : s))

  /** One thing at a time: a second press while the first is on its way does nothing. */
  const once = async (what: () => Promise<void>) => {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    await what()
    sending.current = false
    if (here.current) setBusy(false)
  }
  const opening = (to: Forms, at: Step) => { started(); setFailed(''); setForms(to); go(at) }

  /** The form filled in with what was signed. What someone already changed in it is kept. */
  const again = (decision: string, pressed = true) => once(async () => {
    const known = Object.values(forms.old).find((o) => o.id === decision)
    if (known && forms.drafts[known.kind]) return opening({ ...forms, open: known.kind, old: { ...forms.old, [known.kind]: { ...known, again: pressed } } }, FORM)
    started()
    setFailed('')
    try {
      const old = await ask<Again>(`/api/lineage/tables/${encodeURIComponent(t!.id)}/again`, { decision })
      const { place, sources, words, source_kind, team, until } = old
      if (here.current) opening({ ...forms, open: old.kind, old: { ...forms.old, [old.kind]: { ...old, again: pressed } }, drafts: { ...forms.drafts, [old.kind]: { place, sources, words, source_kind, team, until } } },
        { is: 'form', problems: old.wrong, said: '', old: true })
    } catch (e) {
      if (here.current) setFailed(`What was signed couldn't be opened. ${upper(asProblem(e).message)}`)
    }
  })

  const look = async (token: string) => {
    go({ is: 'unknown', token, looking: true, forgotten: false })
    const found = await send<Looked>(`${REVIEWS}/look`, { token }).catch(() => null)
    if (!here.current) return
    if (found?.result === way.done) done(way, taking)
    else if (found?.result === `not ${way.done}`) go({ is: 'stopped', said: `It wasn't ${way.done}. Nothing was written.` })
    else go({ is: 'unknown', token, looking: false, forgotten: found?.result === 'unknown' })
  }

  const old = action && forms.old[action.kind]
  return {
    action, card, way, draft, reason, step, busy, failed, moves, again, old,
    title: old?.again ? old.title : action?.name ?? '',
    /** A decision's own line: what the last check said of it, or what the page was read with. */
    now: (d: Decision): Decision => ({ ...d, ...asTheyAre.find((x) => x.id === d.id) }),
    open(kind: string) {
      if (sending.current) return
      const old = t?.actions.find((a) => a.kind === kind)?.old
      if (old && (!forms.drafts[kind] || forms.old[kind]?.id === old)) void again(old, false)
      else opening({ ...forms, open: kind }, FORM)
    },
    withdraw(on: string) { if (!sending.current) opening({ ...forms, open: on }, FORM) },
    /** What was wrong with a field is no longer known once it changes, so its message goes. Continue checks everything again. */
    write(change: Partial<Draft>) {
      if (!action) return
      setForms({ ...forms, drafts: { ...forms.drafts, [action.kind]: { ...draft, ...change } } })
      corrected(change)
    },
    because(words: string) {
      setForms({ ...forms, reasons: { ...forms.reasons, [taking]: words } })
      corrected({ words })
    },
    close() {
      const { [forms.open]: _, ...drafts } = forms.drafts
      const { [forms.open]: __, ...old } = forms.old
      const { [taking]: ___, ...reasons } = forms.reasons
      setForms({ open: '', drafts, old, reasons: card ? reasons : forms.reasons })
      setStep(FORM)
    },
    back: () => go(FORM),
    check: () => once(async () => {
      const { sources, ...rest } = draft
      const body = card ? { table: t?.id ?? '', kind: 'withdraw', decision: taking, words: reason.trim() }
        : { ...rest, table: t?.id, kind: action?.kind, sources: sources.map((s) => s.id), words: draft.words.trim(), source_kind: draft.source_kind.trim() }
      try {
        const found = await send<Review>(REVIEWS, body)
        if (here.current) shown(found)
      } catch (e) {
        if (here.current) go({ is: 'form', problems: [], said: `It couldn't be checked. ${upper(asProblem(e).message)}` })
      }
    }),
    confirm: (c: Confirm, name: string) => once(async () => {
      // No answer, or one that can't be read, says nothing about what was written: ask, and never send it again
      const found = await send<Written>(way.path, { token: c.token, checked: true, name }).catch(() => null)
      if (!here.current) return
      if (found?.result === way.done) done(way, taking)
      else if (found?.result === 'changed') shown(found.review, `Nothing was ${way.done}, because the facts changed. ${found.changed.join(' ')}`)
      else if (found?.result === 'old') go({ is: 'stopped', said: `This check is more than ${c.minutes} minutes old. Nothing was ${way.done}.` })
      else if (found && stopped(way)[found.result]) go({ is: 'stopped', said: stopped(way)[found.result]! })
      else await look(c.token)
    }),
    look: (token: string) => once(() => look(token)),
  }
}
