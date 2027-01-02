import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { Confirm, Said } from './api'
import type { Deciding, Problems } from './deciding'
import { DECISIONS } from './go'
import { plural, Status, upper } from './parts'
import { local } from './times'

// What signing and withdrawing show alike: a step's heading, what is wrong with a form, the confirm step, and how it ended when nothing was written.

/** Its heading gets the keyboard's place when a person's press brought the step up, unless something in the form is wrong: then that does. */
export function Step({ on, title, children }: { on: Deciding; title: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null)
  const wrong = on.step.is === 'form' && on.step.problems.length > 0
  useEffect(() => { if (on.moves && !wrong) heading.current?.focus() }, [on.moves])
  return (
    <div className="step">
      <h3 ref={heading} tabIndex={-1}>{title}</h3>
      {children}
    </div>
  )
}

/** What ties a field to its label, its hint and its problems. id: the form's own. */
export function fieldOf(id: string, problems: Problems) {
  const wrong = (of: string) => problems.filter((p) => p.field === of).map((p) => upper(p.words))
  return {
    field: (of: string) => ({
      id: `${id}${of}`,
      'aria-invalid': wrong(of).length > 0 || undefined,
      'aria-describedby': [`${id}${of}-hint`, wrong(of).length > 0 && `${id}${of}-wrong`].filter(Boolean).join(' '),
    }),
    beside: (of: string) => wrong(of).length > 0 && <p id={`${id}${of}-wrong`} className="wrong">{wrong(of).join('. ')}</p>,
  }
}

/** Every problem of a form in one place, each a way to its field. It gets the keyboard's place, but not when a corrected field takes its line away. */
export function Wrong({ on, id, problems, labels, old }: { on: Deciding; id: string; problems: Problems; labels: Record<string, string>; old?: boolean }) {
  const summary = useRef<HTMLHeadingElement>(null)
  const n = problems.length
  useEffect(() => { if (on.moves) summary.current?.focus() }, [on.moves])
  if (!n) return null
  return (
    <div className="notice">
      <h4 ref={summary} tabIndex={-1}>{old ? `${plural(n, 'answer')} no longer ${n === 1 ? 'fits' : 'fit'}` : `There ${n === 1 ? 'is' : 'are'} ${plural(n, 'problem')}`}</h4>
      <ul>
        {problems.map((p) => (
          <li key={p.field + p.words}>
            {labels[p.field] ? <button type="button" className="link" onClick={() => document.getElementById(`${id}${p.field}`)?.focus()}>{labels[p.field]}: {p.words}</button> : upper(p.words)}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Which role somebody decides in, when they have several that may. None is picked for them. */
export function Roles({ id, roles, picked, pick, problems, label }: { id: string; roles: string[]; picked: string; pick: (r: string) => void; problems: Problems; label: string }) {
  const { field, beside } = fieldOf(id, problems)
  if (!roles.length) return null
  const { id: first, ...about } = field('role')
  return (
    <fieldset role="radiogroup" {...about}>
      <legend>{label}</legend>
      <p id={`${id}role-hint`} className="muted small">You have more than one role that may do this. The ledger keeps the one you choose.</p>
      {beside('role')}
      {roles.map((r, n) => (
        <label key={r} className="tick"><input id={n ? undefined : first} type="radio" name={`${id}role`} checked={picked === r} onChange={() => pick(r)} /> {r}</label>
      ))}
    </fieldset>
  )
}

/** Something that has no form to stand in. It gets the keyboard's place, because a press or a way back brought it. */
export function Told({ children, calm }: { children: string; calm: boolean }) {
  const place = useRef<HTMLParagraphElement>(null)
  useEffect(() => place.current?.focus(), [children])
  return <p ref={place} tabIndex={-1} role="alert" className={calm ? 'told' : 'notice'}>{children}</p>
}

/** The same, above a form. calm: nothing went wrong, so it has no red bar. A screen reader says it either way. */
export const Above = ({ said, calm }: { said: string; calm?: boolean }) => (said ? <p role="alert" className={calm ? 'told' : 'notice'}>{said}</p> : null)

/** Every step after the form. */
export function AfterForm({ on }: { on: Deciding }) {
  const { step, way } = on
  if (step.is === 'confirm') return <Check key={step.confirm.token} on={on} c={step.confirm} said={step.said} />
  if (step.is === 'writing') return <Step on={on} title={`You proved that it's you. ${way.doing}…`}>{null}</Step>
  if (step.is === 'stopped') return (
    <Step on={on} title={step.said}>
      <p className="buttons">
        <button type="button" aria-disabled={on.busy} onClick={on.check}>{on.busy ? 'Checking…' : 'Check again'}</button>
        <button type="button" className="other" onClick={on.back}>Back to the form</button>
      </p>
    </Step>
  )
  if (step.is === 'unknown') return (
    <Step on={on} title={`We don't know if this was ${way.done}.`}>
      <p role="status">
        {step.looking ? 'Looking in the ledger…'
          : step.forgotten ? 'The app no longer knows this check, so it can’t tell.'
            : `${step.why} Then look again. Nothing is sent a second time.`}
      </p>
      {!step.looking && <p className="buttons"><button type="button" onClick={() => on.look(step.token)}>Look again</button> <a className="button" href={DECISIONS}>Open Decisions</a></p>}
    </Step>
  )
  return null
}

const same = (a: Said, b: Said) => a.status === b.status && a.mark === b.mark

function Check({ on, c, said }: { on: Deciding; c: Confirm; said: string }) {
  const id = useId()
  const { way } = on
  const [ticked, setTicked] = useState(false)
  const [name, setName] = useState('')
  const named = name.trim() === c.name
  const what = `${c.kind === 'link' ? 'a' : 'an'} ${c.kind}`
  const missing = [!ticked && 'tick the box', !named && `type ${c.name}`].filter(Boolean).join(', and ')
  return (
    <Step on={on} title={`You are about to ${way.verb} ${what}`}>
      {said && <p role="alert" className="notice">{said}</p>}
      <ul className="signs">{c.signs.map((s) => <li key={s}>{upper(s)}</li>)}</ul>
      {c.notes.map((n) => <p key={n} className="small">Note: {local(n)}</p>)}
      {c.changes.length > 0 && (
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
      )}
      {c.changes.every((x) => same(x.now, x.after)) && <p>No table's status changes.</p>}
      <form className="fields" noValidate onSubmit={(e) => { e.preventDefault(); if (!missing) on.confirm(c, name) }}>
        {c.real && <p className="notice real"><b>{c.real}</b></p>}
        <p>{way.doing} as <b>{c.signer.name}</b>, {c.signer.role}.</p>
        <label className="tick"><input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} /> {way.tick}</label>
        <div>
          <label htmlFor={`${id}name`}>Type the {c.names}'s name to {way.verb}: <b>{c.name}</b></label>
          <input id={`${id}name`} maxLength={400} autoComplete="off" autoCapitalize="off" spellCheck={false} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        {c.proves && (
          <p id={`${id}proves`}>
            Next you sign in again, to prove that it's you who {way.verb}s <b>the {c.kind} for {c.name}</b>. The sign-in page doesn't name it, and your proof is
            good for this decision only.
          </p>
        )}
        <p className="buttons">
          <button type="submit" className="main" aria-disabled={!!missing || on.busy} aria-describedby={c.proves ? `${id}proves ${id}why` : `${id}why`}>
            {c.proves ? (on.busy ? 'Opening the sign-in page…' : way.proves) : on.busy ? `${way.doing}…` : way.button}
          </button>
          <button type="button" className="other" onClick={() => on.busy || on.back()}>Cancel</button>
          <span id={`${id}why`} className="small">{missing ? `To ${way.verb}: ${missing}.` : `This check can be used for ${c.minutes} minutes${c.proves ? ', the time on the sign-in page included' : ''}.`}</span>
        </p>
      </form>
    </Step>
  )
}

function Is({ said }: { said: Said }) {
  return <><Status status={said.status} />{said.mark && <small>{upper(said.mark)}</small>}</>
}

/** After it was written: the keyboard's place moves here, and what changes in it later is read aloud. */
/** not: nothing came of it, or not all, so it must not look like a success. */
export function Result({ title, not, children }: { title: string; not?: boolean; children: ReactNode }) {
  const place = useRef<HTMLParagraphElement>(null)
  useEffect(() => place.current?.focus(), [])
  return <p ref={place} tabIndex={-1} role="status" className={not ? 'card failed' : 'card signed'}><b>{title}</b> {children}</p>
}
