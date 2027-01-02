import { useEffect, useRef, useState } from 'react'
import { asProblem, ask, send, type Looked, type Problem, type TextsChanged, type TextsConfirm, type TextsProving, type TextsReview, type TextsWaiting, type TextsWritten } from './api'
import { SIGNING, stopped } from './deciding'
import { leavingToProve } from './go'
import { upper } from './parts'
import { justCameBack, ranOut, said as whatCameOfIt } from './proving'

// From one draft, or a list of them, to the ledger: check, show every text, then sign all of it or nothing. It follows deciding.ts, which does this for
// lineage decisions: the service checks everything again and alone decides, and a request without an answer is looked up and never sent again.

const REVIEWS = '/api/descriptions/reviews'
/** What somebody picked: the items in the order shown, each with the draft they read and its mark, and the ones whose own box they ticked. */
export interface Picked { items: { id: string; was: string; after: string }[]; ticked: string[]; role: string }
export type TextsStep =
  | { is: 'pick'; problems: TextsReview['problems']; said: string; calm?: boolean; changed?: TextsChanged | null }
  | { is: 'confirm'; confirm: TextsConfirm; changed?: TextsChanged | null }
  | { is: 'writing' }
  | { is: 'stopped'; said: string }
  | { is: 'unknown'; token: string; looking: boolean; forgotten: boolean; why: string }
  | { is: 'signed'; count: number }
const PICK: TextsStep = { is: 'pick', problems: [], said: '' }
const STOPPED: Record<string, string> = { ...stopped(SIGNING), 'not confirmed': "Nothing was signed. The box wasn't ticked.", 'not proved': "Nothing was signed. You didn't prove that it's you for exactly this." }
export type SigningTexts = ReturnType<typeof useSigningTexts>

/** together: a list signed with one sign-in, also when only one is left in it. signed: it is in the ledger. fresh: a draft is another one by now, so read again. */
export function useSigningTexts({ together, signed, fresh }: { together: boolean; signed: () => void; fresh: () => void }) {
  const [step, setStep] = useState<TextsStep>(PICK)
  const [busy, setBusy] = useState(false)
  const [moves, setMoves] = useState(0) // the keyboard's place follows what a person pressed
  const sending = useRef(false)
  const here = useRef(true)
  useEffect(() => { here.current = true; return () => { here.current = false } }, [])

  const go = (to: TextsStep) => { if (here.current) { setStep(to); setMoves((n) => n + 1) } }
  const once = async (what: () => Promise<void>) => {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    await what()
    sending.current = false
    if (here.current) setBusy(false)
  }
  const shown = ({ changed, confirm, problems }: TextsReview, read: Picked['items'] = []) => {
    if (changed && here.current) fresh()
    // before the sign-in page, only this page knows what the draft said when it was opened
    const both = changed && { ...changed, items: changed.items.map((c) => ({ ...c, old: c.old || read.find((r) => r.id === c.id)?.after || '' })) }
    go(confirm ? { is: 'confirm', confirm, changed: both } : { is: 'pick', problems, said: '', changed: both })
  }
  const look = async (token: string) => {
    go({ is: 'unknown', token, looking: true, forgotten: false, why: '' })
    let why = ''
    const found = await send<Looked>(`${REVIEWS}/look`, { token }).catch((e) => { why = asProblem(e).message; return null })
    if (found?.result === 'signed') done(0)
    else if (found?.result === 'not signed') go({ is: 'stopped', said: "It wasn't signed. Nothing was written." })
    else go({ is: 'unknown', token, looking: false, forgotten: found?.result === 'unknown', why })
  }
  const done = (count: number) => { if (here.current) { go({ is: 'signed', count }); signed() } }
  const ended = async (found: TextsWritten | null, c: TextsConfirm) => {
    if (found?.result === 'signed') done(found.count)
    else if (found?.result === 'changed') shown(found.review)
    else if (found?.result === 'old') go({ is: 'stopped', said: `This check is more than ${c.minutes} minutes old. Nothing was signed.` })
    else if (found && STOPPED[found.result]) go({ is: 'stopped', said: STOPPED[found.result]! })
    else await look(c.token)
  }
  const write = async (c: TextsConfirm) => ended(await send<TextsWritten>('/api/descriptions/sign', { token: c.token, checked: true }).catch(() => null), c)

  return {
    step, busy, moves, together,
    back: () => go(PICK),
    // what changed stays marked while somebody picks: it goes with the next check
    clear: () => setStep((s) => (s.is === 'pick' ? { ...PICK, changed: together ? s.changed : null } : s.is === 'confirm' ? PICK : s)),
    check: ({ items, ticked, role }: Picked) => once(async () => {
      try {
        shown(await send<TextsReview>(REVIEWS, { items: items.map((i) => i.id), was: items.map((i) => i.was), ticked, together, role }), items)
      } catch (e) {
        go({ is: 'pick', problems: [], said: `It couldn't be checked. ${upper(asProblem(e).message)}` })
      }
    }),
    confirm: (c: TextsConfirm) => once(async () => {
      if (!c.proves) return await write(c)
      try {
        const found = await send<TextsProving>('/api/descriptions/prove', { token: c.token, checked: true })
        if (!here.current) return
        if (found.result !== 'prove') return await ended(found, c)
        leavingToProve(found.which)
        window.location.assign(found.to)
      } catch (e) { // this call never writes, so there is nothing to look up
        const { why, message } = asProblem(e)
        go({ is: 'stopped', said: why === 'unreachable' ? whatCameOfIt(why, [], SIGNING) : `Nothing was signed. ${upper(message)}` })
      }
    }),
    /** Back from the sign-in page: what was picked is picked again, and what was proved is signed. */
    comeBack: (which: string, again: (kept: TextsWaiting['kept']) => void) => once(async () => {
      let found: TextsWaiting
      try {
        found = await ask<TextsWaiting>('/api/descriptions/waiting', { which })
      } catch (e) {
        if (!(e as Problem).gone) go({ is: 'stopped', said: `What came of it couldn't be looked up. ${upper(asProblem(e).message)}` })
        return // gone: it was signed already, or it was somebody else's
      }
      if (!here.current) return
      again(found.kept)
      if (found.state === 'proved' && found.confirm) {
        go({ is: 'writing' })
        return await write(found.confirm)
      }
      const said = whatCameOfIt(found.state, found.claims, SIGNING)
      go(ranOut(found.state) ? { is: 'stopped', said } : { is: 'pick', problems: [], said, calm: justCameBack(found.state) })
    }),
    look: (token: string) => once(() => look(token)),
  }
}
