import { useEffect, useRef, useState } from 'react'
import { asProblem, ask, send, type Again, type Confirm, type Decision, type Draft, type Looked, type Problem, type Proving, type Review, type Signed, type TablePage, type Waiting, type Written } from './api'
import { leavingToProve } from './go'
import { upper } from './parts'
import { justCameBack, ranOut, said as whatCameOfIt } from './proving'

// From a form to the ledger: check it, show what it changes, then write it. Signing and withdrawing go through the same steps, and only one is
// open on a page at a time. The service checks everything again, and it alone decides. Where people sign in, the way to the ledger goes past the
// sign-in page: the service keeps what was typed, and this page is opened again when they come back.

const REVIEWS = '/api/lineage/reviews'

/** again: whether Sign again opened it. Changing one that is in use starts from its old answers too. */
type Old = Again & { again: boolean }
/** What someone wrote and hasn't signed. open: the kind of decision being made, or the card a decision is being withdrawn on. */
export interface Forms { open: string; drafts: Record<string, Draft>; old: Record<string, Old>; reasons: Record<string, string>; roles: Record<string, string> }
export const NOTHING_WRITTEN: Forms = { open: '', drafts: {}, old: {}, reasons: {}, roles: {} }  // roles: the one a decision is withdrawn in, when there are several

const TAKING = 'withdraw/'
/** A decision can be in two groups of one list, so a card is known by its group as well. */
export const cardOf = (group: string, decision: string) => `${TAKING}${group}/${decision}`

export type Problems = Review['problems']
export type Step =
  | { is: 'form'; problems: Problems; said: string; calm?: boolean; old?: boolean } // calm: said isn't about an error. old: the problems are about what was signed before, not about what was typed
  | { is: 'confirm'; confirm: Confirm; said: string }
  | { is: 'writing' }                            // proved, and on its way to the ledger
  | { is: 'stopped'; said: string }              // nothing was written, and it can be checked again
  | { is: 'unknown'; token: string; looking: boolean; forgotten: boolean; why: string } // why: what stopped it from being looked up

const FORM: Step = { is: 'form', problems: [], said: '' }

export interface Way { path: string; done: 'signed' | 'withdrawn'; verb: string; button: string; proves: string; doing: string; tick: string }
export const SIGNING: Way = { path: '/api/lineage/sign', done: 'signed', verb: 'sign', button: 'Sign', proves: "Prove it's me and sign", doing: 'Signing', tick: 'I have checked this, and I am signing it.' }
export const WITHDRAWING: Way = { path: '/api/lineage/withdraw', done: 'withdrawn', verb: 'withdraw', button: 'Withdraw', proves: "Prove it's me and withdraw", doing: 'Withdrawing', tick: 'I have checked this, and I am withdrawing it.' }

export const stopped = (way: Way): Record<string, string> => ({
  used: `This check was already used. Nothing more was ${way.done}.`,
  'not confirmed': `Nothing was ${way.done}. The box wasn't ticked, or the name wasn't the right one.`,
  busy: `Couldn't save. Nothing was ${way.done}. Another program was writing to the ledger. Try again in a moment.`,
  down: `Couldn't save. Nothing was ${way.done}. The ledger's database doesn't answer. Try again in a moment.`,
  refused: `Nothing was ${way.done}. The ledger refused it.`,
  clocks: `Nothing was ${way.done}. This computer's clock and the sign-in service's clock don't agree. Ask your administrator to check the clock, then try again.`,
  'not proved': `Nothing was ${way.done}. You didn't prove that it's you for this decision.`,
  'no trail': whatCameOfIt('no trail', [], way),
  'proof too old': `${whatCameOfIt('late', [], way)}`,
})

interface Asked { t?: TablePage; forms: Forms; setForms: (f: Forms) => void; started: () => void; done: (way: Way, decision: string) => void; cards?: string[] }
export type Deciding = ReturnType<typeof useDeciding>

/** t: the table whose page this is, or none on the Decisions screen, where nothing is signed. cards: the ones on the page. */
export function useDeciding({ t, forms, setForms, started, done, cards = [] }: Asked) {
  const [step, setStep] = useState<Step>(FORM)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const [calm, setCalm] = useState(false)       // failed isn't about an error: somebody came back by themselves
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
  const draft: Draft = { sources: [], words: '', source_kind: '', team: '', until: '', role: '', ...kept, place }
  const reason = forms.reasons[taking] ?? ''
  const role = forms.roles[taking] ?? ''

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
  const opening = (to: Forms, at: Step) => { started(); setFailed(''); setCalm(false); setForms(to); go(at) }

  /** The form filled in with what was signed. What someone already changed in it is kept. */
  const again = (decision: string, pressed = true) => once(async () => {
    const known = Object.values(forms.old).find((o) => o.id === decision)
    if (known && forms.drafts[known.kind]) return opening({ ...forms, open: known.kind, old: { ...forms.old, [known.kind]: { ...known, again: pressed } } }, FORM)
    started()
    setFailed('')
    setCalm(false)
    try {
      const old = await ask<Again>(`/api/lineage/tables/${encodeURIComponent(t!.id)}/again`, { decision })
      const { place, sources, words, source_kind, team, until } = old
      if (here.current) opening({ ...forms, open: old.kind, old: { ...forms.old, [old.kind]: { ...old, again: pressed } }, drafts: { ...forms.drafts, [old.kind]: { place, sources, words, source_kind, team, until, role: '' } } },
        { is: 'form', problems: old.wrong, said: '', old: true })
    } catch (e) {
      if (here.current) setFailed(`What was signed couldn't be opened. ${upper(asProblem(e).message)}`)
    }
  })

  const look = async (token: string, way: Way, taking: string) => {
    go({ is: 'unknown', token, looking: true, forgotten: false, why: '' })
    let why = ''
    const found = await send<Looked>(`${REVIEWS}/look`, { token }).catch((e) => { why = asProblem(e).message; return null })
    if (!here.current) return
    if (found?.result === way.done) done(way, taking)
    else if (found?.result === `not ${way.done}`) go({ is: 'stopped', said: `It wasn't ${way.done}. Nothing was written.` })
    else go({ is: 'unknown', token, looking: false, forgotten: found?.result === 'unknown', why })
  }

  /** What came of a request that wrote nothing, or wrote it. */
  const ended = async (found: Written | null, c: Confirm, way: Way, taking: string) => {
    if (found && (found.result === 'signed' || found.result === 'withdrawn')) done(way, taking || found.decision || '')
    else if (found?.result === 'changed') shown(found.review, found.changed.join(' '))
    else if (found?.result === 'old') go({ is: 'stopped', said: `This check is more than ${c.minutes} minutes old. Nothing was ${way.done}.` })
    else if (found && stopped(way)[found.result]) go({ is: 'stopped', said: stopped(way)[found.result]! })
    else await look(c.token, way, taking)
  }
  // No answer, or one that can't be read, says nothing about what was written: ask, and never send it again
  const write = async (c: Confirm, name: string, way: Way, taking: string) => {
    const found = await send<Written>(way.path, { token: c.token, checked: true, name }).catch(() => null)
    if (here.current) await ended(found, c, way, taking)
  }

  /** Back from the sign-in page, or from half way with the Back button. The form is filled in as it was, and what was proved is written. */
  const comeBack = (which: string) => once(async () => {
    let found: Waiting
    try {
      found = await ask<Waiting>('/api/lineage/waiting', { which })
    } catch (e) {
      const why = e as Problem
      if (here.current && !why.gone) setFailed(`What came of it couldn't be looked up. ${upper(asProblem(e).message)}`)
      return // gone: it was signed already, or it was somebody else's
    }
    if (!here.current) return
    const { state, claims, confirm, kept } = found
    const takes = kept.kind === 'withdraw'
    const way = takes ? WITHDRAWING : SIGNING
    const open = !takes ? kept.kind : cards.includes(kept.open) ? kept.open : cards.find((c) => c.endsWith(`/${kept.decision}`)) ?? ''
    const { place, sources, words, source_kind, team, until, role } = kept
    setForms(takes ? { ...NOTHING_WRITTEN, open, reasons: { [kept.decision]: words }, roles: { [kept.decision]: role } }
      : { ...NOTHING_WRITTEN, open, drafts: { [open]: { place, sources, words, source_kind, team, until, role } } })
    const fits = takes ? !!open : t?.actions.some((a) => a.kind === open && a.ready)
    const proved = state === 'proved' && confirm
    if (proved) {
      go({ is: 'writing' })
      return await write(confirm, confirm.name, way, takes ? kept.decision : '')
    }
    const said = whatCameOfIt(state, claims, way)
    const calm = justCameBack(state)
    if (!fits) { setCalm(calm); setFailed(said) } // there is no form any more: the role went, or somebody else decided
    else go(ranOut(state) ? { is: 'stopped', said } : { is: 'form', problems: [], said, calm })
  })

  const old = action && forms.old[action.kind]
  return {
    action, card, way, draft, reason, role, step, busy, failed, calm, moves, again, old, comeBack,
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
    withdrawAs(role: string) {
      setForms({ ...forms, roles: { ...forms.roles, [taking]: role } })
      corrected({ role })
    },
    close() {
      const { [forms.open]: _, ...drafts } = forms.drafts
      const { [forms.open]: __, ...old } = forms.old
      const { [taking]: ___, ...reasons } = forms.reasons
      setForms({ ...forms, open: '', drafts, old, reasons: card ? reasons : forms.reasons })
      setStep(FORM)
    },
    back: () => go(FORM),
    check: () => once(async () => {
      const { sources, ...rest } = draft
      const body = card ? { table: t?.id ?? '', kind: 'withdraw', decision: taking, words: reason.trim(), role }
        : { ...rest, table: t?.id, kind: action?.kind, sources: sources.map((s) => s.id), words: draft.words.trim(), source_kind: draft.source_kind.trim() }
      try {
        const found = await send<Review>(REVIEWS, body)
        if (here.current) shown(found)
      } catch (e) {
        if (here.current) go({ is: 'form', problems: [], said: `It couldn't be checked. ${upper(asProblem(e).message)}` })
      }
    }),
    confirm: (c: Confirm, name: string) => once(async () => {
      if (!c.proves) return await write(c, name, way, taking)
      try {
        const found = await send<Proving>('/api/lineage/prove', { token: c.token, checked: true, name, opened: forms.open })
        if (!here.current) return
        if (found.result !== 'prove') return await ended(found, c, way, taking)
        leavingToProve(found.which)
        window.location.assign(found.to)
      } catch (e) { // this call never writes, so there is nothing to look up
        const { why, message } = asProblem(e)
        if (here.current) go({ is: 'stopped', said: why === 'unreachable' ? whatCameOfIt(why, [], way) : `Nothing was ${way.done}. ${upper(message)}` })
      }
    }),
    look: (token: string) => once(() => look(token, way, taking)),
  }
}
