import { useId, useRef } from 'react'
import type { Decision } from './api'
import { cardOf, type Deciding } from './deciding'
import { toTable } from './go'
import { Blocked, upper, type Action } from './parts'
import { Above, AfterForm, fieldOf, Roles, Step, Wrong } from './Steps'
import { momentInZone } from './times'

interface Card { d: Decision; on: Deciding; group?: string; here?: string; nobody?: string; again: (d: Decision) => void }

/** One signed decision: what was said, by which role and when, whether it counts, and what may be done. Never who. here: the table whose page this is on. */
export function DecisionCard({ d: read, on, group = '', here, nobody, again }: Card) {
  const d = on.now(read)
  const withdraw = useRef<HTMLButtonElement>(null)
  const open = d.tables.filter((t) => t.id !== here)
  const about = `the ${d.kind.toLowerCase()} for ${d.about}`
  const gone = d.state === 'withdrawn'
  const actions: Action[] = gone ? [] : [...(d.withdraw ? [{ name: 'Withdraw', about, why: d.withdraw }] : []), ...(d.again ? [{ name: 'Sign again', about, why: d.again }] : [])]
  const ready = d.here ? actions.filter((a) => !a.why.length) : []
  const card = cardOf(group, d.id)
  const taking = on.card === card
  return (
    <div className={d.counts ? 'said' : 'said off'}>
      <p><b>{d.kind}: {d.about}</b></p>
      {d.filled_from.length > 0 && <p>Filled from {d.filled_from.join(', ')}</p>}
      {d.words && <p>“{d.words}”</p>}
      {d.source_kind && <p>{upper(d.source_kind)}, {d.team}</p>}
      {d.until && <p>Accepted until {d.until}{d.times > 1 && `, accepted ${d.times} times`}</p>}
      <p className="muted small">
        {gone ? 'Withdrawn' : 'Signed'} by a {d.role || 'signer whose role was not recorded'} on {momentInZone(d.signed_at)}.{' '}
        {!gone && `${upper(d.state)}${d.counts ? '' : ', so it counts for nothing'}.`}
      </p>
      {d.remarks.map((r) => <p key={r} className="small">{upper(r)}</p>)}
      {open.length > 0 && (
        <p className="buttons">{open.slice(0, 5).map((t) => <a key={t.id} className="button" href={toTable(t.id)}>Open {t.name}<span className="unseen"> in {t.model}</span></a>)}
          {open.length > 5 && <span className="muted small">and {open.length - 5} more tables</span>}</p>
      )}
      {!here && !open.length && <p className="muted small">No table's trail reaches it now.</p>}
      {ready.length > 0 && (!taking || on.step.is === 'form') && (
        <p className="buttons">
          {ready.map((a) => a.name === 'Withdraw'
            ? <button key={a.name} ref={withdraw} type="button" aria-expanded={taking} onClick={() => on.withdraw(card)}>{a.name}<span className="unseen"> {about}</span></button>
            : <button key={a.name} type="button" onClick={() => again(d)}>{a.name}<span className="unseen"> {about}</span></button>)}
        </p>
      )}
      <Blocked actions={actions.filter((a) => !ready.includes(a))} nobody={nobody} />
      {taking && on.step.is === 'form' && <Reason on={on} about={about} roles={d.roles} cancel={() => { on.close(); withdraw.current?.focus() }} />}
      {taking && <AfterForm on={on} />}
    </div>
  )
}

function Reason({ on, about, roles, cancel }: { on: Deciding; about: string; roles: string[]; cancel: () => void }) {
  const id = useId()
  const { problems, said, calm } = on.step.is === 'form' ? on.step : { problems: [], said: '', calm: false }
  const { field, beside } = fieldOf(id, problems)
  return (
    <Step on={on} title={`Withdraw ${about}`}>
      <Above said={said} calm={calm} />
      <Wrong on={on} id={id} problems={problems} labels={{ words: 'Reason', role: 'Withdraw as' }} />
      <form className="fields" noValidate onSubmit={(e) => { e.preventDefault(); on.check() }}>
        <div>
          <label htmlFor={`${id}words`}>Reason</label>
          <p id={`${id}words-hint`} className="muted small">Why is it taken back? 10 to 300 characters. Name a team or a role, never a person.</p>
          {beside('words')}
          <textarea {...field('words')} rows={3} maxLength={1000} value={on.reason} onChange={(e) => on.because(e.target.value)} />
        </div>
        <Roles id={id} roles={roles} picked={on.role} pick={on.withdrawAs} problems={problems} label="Withdraw as" />
        <p className="buttons">
          <button type="submit" className="main" aria-disabled={on.busy}>{on.busy ? 'Checking…' : 'Continue'}</button>
          <button type="button" className="other" onClick={() => on.busy || cancel()}>Cancel</button>
          <span className="muted small">Nothing is withdrawn yet. The next step shows what would change.</span>
        </p>
      </form>
    </Step>
  )
}
