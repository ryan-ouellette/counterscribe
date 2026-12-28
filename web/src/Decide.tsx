import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { asProblem, ask, isStopped, send, useNewest, type Confirm, type Draft, type Looked, type Place, type Places, type Review, type Said, type Signed, type TablePage } from './api'
import { DECISIONS } from './go'
import { Blocked, day, plural, Status, upper } from './parts'

// Signing one decision about a table: a form, what it would change, and Sign. The service checks everything again, and it alone decides.

const REVIEWS = '/api/lineage/reviews'
const MOST_SOURCES = 10

/** What someone wrote and hasn't signed, for each kind of decision. open: the one on the screen. */
export interface Forms { open: string; drafts: Record<string, Draft> }
export const NOTHING_WRITTEN: Forms = { open: '', drafts: {} }

type Problems = Review['problems']
type Step =
  | { is: 'form'; problems: Problems; said: string }
  | { is: 'confirm'; confirm: Confirm; said: string }
  | { is: 'stopped'; said: string }              // nothing was signed, and it can be checked again
  | { is: 'unknown'; token: string; looking: boolean; forgotten: boolean }

const FORM: Step = { is: 'form', problems: [], said: '' }
const CHANGED = 'Nothing was signed. The facts changed since you checked them.'
const STOPPED: Record<string, string> = {
  used: 'This check was already used. Nothing more was signed.',
  'not confirmed': "Nothing was signed. The box wasn't ticked, or the name wasn't the table's.",
  busy: 'Nothing was signed. Another program was writing to the ledger.',
  refused: 'Nothing was signed. The ledger refused it.',
}

export type Deciding = ReturnType<typeof useDecide>

export function useDecide(t: TablePage, forms: Forms, setForms: (f: Forms) => void, started: () => void, signed: () => void) {
  const [step, setStep] = useState<Step>(FORM)
  const [busy, setBusy] = useState(false)
  const sending = useRef(false)
  const here = useRef(true)
  // The keyboard's place follows what a person pressed. It never moves because the page was read again.
  const [moves, setMoves] = useState(0)
  useEffect(() => { here.current = true; return () => { here.current = false } }, [])

  const action = t.actions.find((a) => a.kind === forms.open && a.ready)
  const kept = action && forms.drafts[action.kind]
  const places = action?.places ?? []
  const place = places.find((p) => p.id === kept?.place)?.id ?? places[0]?.id ?? ''
  const draft: Draft = { sources: [], words: '', source_kind: '', team: '', until: '', ...kept, place }

  const go = (to: Step) => { setStep(to); setMoves((n) => n + 1) }
  const shown = ({ problems, confirm }: Review, said = '') => go(confirm ? { is: 'confirm', confirm, said } : { is: 'form', problems, said })

  /** One thing at a time: a second press while the first is on its way does nothing. */
  const once = async (what: () => Promise<void>) => {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    await what()
    sending.current = false
    if (here.current) setBusy(false)
  }

  const look = async (token: string) => {
    go({ is: 'unknown', token, looking: true, forgotten: false })
    const found = await send<Looked>(`${REVIEWS}/look`, { token }).catch(() => null)
    if (!here.current) return
    if (found?.result === 'signed') signed()
    else if (found?.result === 'not signed') go({ is: 'stopped', said: "It wasn't signed. Nothing was written." })
    else go({ is: 'unknown', token, looking: false, forgotten: found?.result === 'unknown' })
  }

  return {
    action, draft, step, busy, moves,
    open(kind: string) {
      if (sending.current) return
      started()
      setForms({ ...forms, open: kind })
      go(FORM)
    },
    /** What was wrong with a field is no longer known once it changes, so its message goes. Continue checks everything again. */
    write(change: Partial<Draft>) {
      if (!action) return
      setForms({ ...forms, drafts: { ...forms.drafts, [action.kind]: { ...draft, ...change } } })
      setStep((s) => (s.is === 'form' ? { ...s, problems: s.problems.filter((p) => !(p.field in change)) } : s))
    },
    close() {
      const { [forms.open]: _, ...drafts } = forms.drafts
      setForms({ open: '', drafts })
      setStep(FORM)
    },
    back: () => go(FORM),
    check: () => once(async () => {
      if (!action) return
      const { sources, ...rest } = draft
      const body = { ...rest, table: t.id, kind: action.kind, sources: sources.map((s) => s.id), words: draft.words.trim(), source_kind: draft.source_kind.trim() }
      try {
        const found = await send<Review>(REVIEWS, body)
        if (here.current) shown(found)
      } catch (e) {
        if (here.current) go({ is: 'form', problems: [], said: `It couldn't be checked. ${upper(asProblem(e).message)}` })
      }
    }),
    sign: (confirm: Confirm, name: string) => once(async () => {
      // No answer, or one that can't be read, says nothing about what was written: ask, and never send it again
      const found = await send<Signed>('/api/lineage/sign', { token: confirm.token, checked: true, name }).catch(() => null)
      if (!here.current) return
      if (found?.result === 'signed') signed()
      else if (found?.result === 'changed') shown(found.review, CHANGED)
      else if (found?.result === 'old') go({ is: 'stopped', said: `This check is more than ${confirm.minutes} minutes old. Nothing was signed.` })
      else if (found && STOPPED[found.result]) go({ is: 'stopped', said: STOPPED[found.result]! })
      else await look(confirm.token)
    }),
    look: (token: string) => once(() => look(token)),
  }
}

export function Decide({ t, on, nobody }: { t: TablePage; on: Deciding; nobody: string }) {
  const { action, step } = on
  const buttons = useRef<Record<string, HTMLButtonElement | null>>({})
  const ready = t.actions.filter((a) => a.ready)
  const choosing = !action || step.is === 'form'
  return (
    <>
      {choosing && ready.length > 0 && (
        <p className="buttons">
          {ready.map((a) => (
            <button key={a.kind} ref={(b) => { buttons.current[a.kind] = b }} type="button" aria-expanded={a === action} onClick={() => on.open(a.kind)}>{a.name}</button>
          ))}
        </p>
      )}
      {choosing && !action && <Blocked actions={t.actions.filter((a) => !a.ready).map((a) => ({ name: a.name, why: a.why_not }))} nobody={nobody} />}
      {action && step.is === 'form' && (
        <Form key={action.kind} t={t} on={on} name={action.name} problems={step.problems} said={step.said}
          cancel={() => { on.close(); buttons.current[action.kind]?.focus() }} />
      )}
      {action && step.is === 'confirm' && <Check key={step.confirm.token} on={on} c={step.confirm} said={step.said} />}
      {action && step.is === 'stopped' && (
        <Step on={on} title={step.said}>
          <p className="buttons">
            <button type="button" aria-disabled={on.busy} onClick={on.check}>{on.busy ? 'Checking…' : 'Check again'}</button>
            <button type="button" className="other" onClick={on.back}>Back to the form</button>
          </p>
        </Step>
      )}
      {action && step.is === 'unknown' && (
        <Step on={on} title="We don't know if this was signed.">
          <p role="status">
            {step.looking ? 'Looking in the ledger…'
              : step.forgotten ? 'The app no longer knows this check, so it can’t tell.'
                : "The app isn't answering. Check that it is still running, then look again. Nothing is sent a second time."}
          </p>
          {!step.looking && <p className="buttons"><button type="button" onClick={() => on.look(step.token)}>Look again</button> <a className="button" href={DECISIONS}>Open Decisions</a></p>}
        </Step>
      )}
    </>
  )
}

/** One step of signing. Its heading gets the keyboard's place when a person's press brought it up. */
function Step({ on, title, children }: { on: Deciding; title: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { if (on.moves) heading.current?.focus() }, [on.moves])
  return (
    <div className="step">
      <h3 ref={heading} tabIndex={-1}>{title}</h3>
      {children}
    </div>
  )
}

const LABELS: Record<string, Record<string, string>> = {
  lineage_link: { sources: 'Filled from', words: 'Note' },
  lineage_load: { words: "How it's loaded", source_kind: 'Kind of source', team: 'Team' },
  lineage_exception: { words: 'Reason', until: 'Accept until' },
}
const LENGTH = '10 to 300 characters. Name a team or a role, never a person.'
const HINTS: Record<string, string> = {
  lineage_link: `How do you know? ${LENGTH}`,
  lineage_load: `What fills it, and how often? ${LENGTH}`,
  lineage_exception: `Why is this acceptable for now? ${LENGTH}`,
}

function Form({ t, on, name, problems, said, cancel }: { t: TablePage; on: Deciding; name: string; problems: Problems; said: string; cancel: () => void }) {
  const id = useId()
  const summary = useRef<HTMLHeadingElement>(null)
  const { draft, write, busy } = on
  const action = on.action!
  const labels = LABELS[action.kind]!
  const wrong = (field: string) => problems.filter((p) => p.field === field).map((p) => upper(p.words))
  useEffect(() => { if (on.moves) summary.current?.focus() }, [on.moves])      // not when a corrected field takes its line away

  /** What ties a field to its label, its hint and its problems. */
  const field = (of: string, hint = true) => ({
    id: `${id}${of}`,
    'aria-invalid': wrong(of).length > 0 || undefined,
    'aria-describedby': [hint && `${id}${of}-hint`, wrong(of).length > 0 && `${id}${of}-wrong`].filter(Boolean).join(' ') || undefined,
  })
  const Beside = (of: string) => wrong(of).length > 0 && <p id={`${id}${of}-wrong`} className="wrong">{wrong(of).join('. ')}</p>
  const place = action.places.find((p) => p.id === draft.place)

  return (
    <Step on={on} title={name}>
      {said && <p role="alert" className="notice">{said}</p>}
      {problems.length > 0 && (
        <div className="notice">
          <h4 ref={summary} tabIndex={-1}>There {problems.length === 1 ? 'is' : 'are'} {plural(problems.length, 'problem')}</h4>
          <ul>
            {problems.map((p) => (
              <li key={p.field + p.words}>
                {labels[p.field] ? <button type="button" className="link" onClick={() => document.getElementById(`${id}${p.field}`)?.focus()}>{labels[p.field]}: {p.words}</button> : upper(p.words)}
              </li>
            ))}
          </ul>
        </div>
      )}
      <form className="fields" noValidate onSubmit={(e) => { e.preventDefault(); on.check() }}>
        {action.places.length > 1 ? (
          <div>
            <label htmlFor={`${id}place`}>About</label>
            <select id={`${id}place`} value={draft.place} onChange={(e) => write({ place: e.target.value, sources: [] })}>
              {action.places.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </div>
        ) : <p>About: <b>{place?.name}</b></p>}

        {labels.sources && (
          <fieldset>
            <legend>{labels.sources}</legend>
            {Beside('sources')}
            <Sources key={draft.place} table={t.id} place={draft.place} picked={draft.sources} pick={(sources) => write({ sources })} field={field('sources')} />
          </fieldset>
        )}

        <div>
          <label htmlFor={`${id}words`}>{labels.words}</label>
          <p id={`${id}words-hint`} className="muted small">{HINTS[action.kind]}</p>
          {Beside('words')}
          <textarea {...field('words')} rows={3} maxLength={1000} value={draft.words} onChange={(e) => write({ words: e.target.value })} />
        </div>

        {labels.source_kind && (
          <div>
            <label htmlFor={`${id}source_kind`}>{labels.source_kind}</label>
            <p id={`${id}source_kind-hint`} className="muted small">Pick one, or type your own.</p>
            {Beside('source_kind')}
            <input {...field('source_kind')} list={`${id}kinds`} maxLength={200} autoComplete="off" value={draft.source_kind} onChange={(e) => write({ source_kind: e.target.value })} />
            <datalist id={`${id}kinds`}>{t.form!.source_kinds.map((k) => <option key={k} value={k} />)}</datalist>
          </div>
        )}
        {labels.team && (
          <div>
            <label htmlFor={`${id}team`}>{labels.team}</label>
            <p id={`${id}team-hint`} className="muted small">The team that looks after the load.</p>
            {Beside('team')}
            <select {...field('team')} value={draft.team} onChange={(e) => write({ team: e.target.value })}>
              <option value="">Choose a team</option>
              {t.form!.teams.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
          </div>
        )}
        {labels.until && (
          <div>
            <label htmlFor={`${id}until`}>{labels.until}</label>
            <p id={`${id}until-hint`} className="muted small">From {day(t.form!.first_day)} to {day(t.form!.last_day)}. It ends at the end of that day, by this computer's date.</p>
            {Beside('until')}
            <input {...field('until')} type="date" min={t.form!.first_day} max={t.form!.last_day} value={draft.until} onChange={(e) => write({ until: e.target.value })} />
          </div>
        )}
        <p className="buttons">
          <button type="submit" className="main" aria-disabled={busy}>{busy ? 'Checking…' : 'Continue'}</button>
          <button type="button" className="other" onClick={() => busy || cancel()}>Cancel</button>
          <span className="muted small">Nothing is signed yet. The next step shows what would change.</span>
        </p>
      </form>
    </Step>
  )
}

interface Picking { table: string; place: string; picked: Place[]; pick: (p: Place[]) => void; field: { id: string } }

function Sources({ table, place, picked, pick, field }: Picking) {
  const [text, setText] = useState('')
  const [found, setFound] = useState<Places>()
  const [problem, setProblem] = useState('')
  const newest = useNewest()
  const find = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const wait = setTimeout(() => ask<Places>(`/api/lineage/tables/${encodeURIComponent(table)}/sources`, { place, text }, newest()).then(
      (list) => { setProblem(''); setFound(list) },
      (e) => { if (!isStopped(e)) { setFound(undefined); setProblem(asProblem(e).message) } }), text ? 200 : 0)
    return () => clearTimeout(wait)
  }, [table, place, text, newest])
  const full = picked.length >= MOST_SOURCES
  const has = (s: Place) => picked.some((p) => p.id === s.id)
  return (
    <>
      <p id={`${field.id}-hint`} className="muted small">Pick 1 to {MOST_SOURCES} tables of the same warehouse.</p>
      {picked.length > 0 && (
        <ul className="picked" aria-label="Picked">
          {picked.map((p) => (
            <li key={p.id}>{p.name} <button type="button" className="quiet" onClick={() => { pick(picked.filter((x) => x.id !== p.id)); find.current?.focus() }}>Remove<span className="unseen"> {p.name}</span></button></li>
          ))}
        </ul>
      )}
      <label htmlFor={field.id}>Find a table</label>
      <input {...field} ref={find} type="search" maxLength={200} autoComplete="off" value={text} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') e.preventDefault() }} />
      <p role="status" className="muted small">
        {problem ? upper(problem) : !found ? 'Listing the tables…' : !found.total ? 'No table matches.'
          : found.total > found.items.length ? `The first ${found.items.length} of ${plural(found.total, 'table')}. Type to find others.` : plural(found.total, 'table')}
        {full && ` ${MOST_SOURCES} are picked, which is the most.`}
      </p>
      {found && found.items.length > 0 && (
        <ul className="choices">
          {found.items.map((s) => (
            <li key={s.id}>
              <label><input type="checkbox" checked={has(s)} disabled={full && !has(s)} onChange={(e) => pick(e.target.checked ? [...picked, s] : picked.filter((p) => p.id !== s.id))} /> {s.name}</label>
            </li>
          ))}
        </ul>
      )}
      {found?.note && <p className="muted small">{upper(found.note)}</p>}
    </>
  )
}

function Check({ on, c, said }: { on: Deciding; c: Confirm; said: string }) {
  const id = useId()
  const [ticked, setTicked] = useState(false)
  const [name, setName] = useState('')
  const named = name.trim() === c.name
  const missing = [!ticked && 'tick the box', !named && `type ${c.name}`].filter(Boolean).join(', and ')
  return (
    <Step on={on} title={`You are about to sign ${c.kind === 'link' ? 'a' : 'an'} ${c.kind}`}>
      {said && <p role="alert" className="notice">{said}</p>}
      <ul className="signs">{c.signs.map((s) => <li key={s}>{upper(s)}</li>)}</ul>
      {c.notes.map((n) => <p key={n} className="small">Note: {n}</p>)}
      <table role="table" aria-label="What changes">
        <thead role="rowgroup"><tr role="row">{['What changes', 'Now', 'After'].map((h) => <th key={h} role="columnheader" scope="col">{h}</th>)}</tr></thead>
        <tbody role="rowgroup">
          {c.changes.map((x) => (
            <tr key={x.table} role="row">
              <th role="rowheader" scope="row">{x.table}</th>
              <td role="cell" data-head="Now"><Is said={x.now} /></td>
              <td role="cell" data-head="After"><Is said={x.after} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <form className="fields" noValidate onSubmit={(e) => { e.preventDefault(); if (!missing) on.sign(c, name) }}>
        <p>Signing as <b>{c.signer.name}</b>, {c.signer.role}.</p>
        <label className="tick"><input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} /> I have checked this, and I am signing it.</label>
        <div>
          <label htmlFor={`${id}name`}>Type the table's name to sign: <b>{c.name}</b></label>
          <input id={`${id}name`} maxLength={400} autoComplete="off" autoCapitalize="off" spellCheck={false} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <p className="buttons">
          <button type="submit" className="main" aria-disabled={!!missing || on.busy} aria-describedby={`${id}why`}>{on.busy ? 'Signing…' : 'Sign'}</button>
          <button type="button" className="other" onClick={() => on.busy || on.back()}>Cancel</button>
          <span id={`${id}why`} className="small">{missing ? `To sign: ${missing}.` : `This check can be signed for ${c.minutes} minutes.`}</span>
        </p>
      </form>
    </Step>
  )
}

function Is({ said }: { said: Said }) {
  return <><Status status={said.status} />{said.mark && <small>{upper(said.mark)}</small>}</>
}
