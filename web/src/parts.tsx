import { useEffect, useId, useRef, type ReactNode } from 'react'
import { asProblem, type Decision, type Problem } from './api'
import { hasMoved, toTable } from './go'
import { LOOKS, NAME } from './generated/core'

export function Icon({ path }: { path: string }) {
  return (
    <svg className="icon" viewBox="0 0 12 12" aria-hidden="true">
      <path d={path} />
    </svg>
  )
}

/** A status: always its icon and its words, never color alone. */
export function Status({ status, count }: { status: string; count?: number }) {
  const { look, icon } = LOOKS[status]!
  return (
    <span className={`status look-${look}`}>
      <Icon path={icon} />
      {status}
      {count !== undefined && <b>{count}</b>}
    </span>
  )
}

/** The top of a screen. After a change of page the keyboard's place moves here, and so it does when Read again takes its own button away. */
export function Title({ page, readAt, readAgain, children }: { page: string; readAt?: string; readAgain?: () => void; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    document.title = `${page} | ${NAME}`
    if (!hasMoved()) return
    window.scrollTo(0, 0)
    heading.current?.focus()
  }, [page])
  return (
    <div className="title">
      <h1 ref={heading} tabIndex={-1}>{children}</h1>
      {readAt && readAgain && (
        <p className="muted">{when(readAt)} <button type="button" className="quiet" onClick={() => { heading.current?.focus(); readAgain() }}>Read again</button></p>
      )}
    </div>
  )
}

/** Said once, while lineage is worked out. */
export function Working({ on }: { on: boolean }) {
  return <p role="status" className={on ? 'card' : 'unseen'}>{on ? 'Working out lineage…' : ''}</p>
}

/** What is shown in place of results that couldn't be worked out. Try again takes its own button away, so the keyboard's place moves to the screen's heading. */
export function Failed({ title, problem, again }: { title: string; problem: Problem; again: () => void }) {
  return (
    <div className="card failed" role="alert">
      <h2>{title}</h2>
      <p className="problem">{asProblem(problem).message}</p>
      {problem.details && <details><summary>Technical details</summary><p className="problem small">{problem.details}</p></details>}
      <button type="button" onClick={() => { (document.querySelector('h1') ?? document.getElementById('content'))?.focus(); again() }}>Try again</button>
    </div>
  )
}

export interface Action { name: string; about?: string; why: string[] }

/** Actions that can't be used, with why. Tab still reaches each button, and its reason is read aloud with it. Actions with the same reason share it.
 *  Why always comes from the service. nobody: the ID of the line that says why nobody can sign, for the ones with no reason of their own. */
export function Blocked({ actions, nobody }: { actions: Action[]; nobody?: string }) {
  const id = useId()
  const groups: Action[][] = []
  for (const a of actions) {
    const last = groups.at(-1)
    if (last && last[0]!.why.join('\n') === a.why.join('\n')) last.push(a)
    else groups.push([a])
  }
  return groups.map((group, i) => {
    const why = group[0]!.why
    return (
      <div className="blocked" key={group[0]!.name}>
        <p className="buttons">
          {group.map((a) => (
            <button key={a.name} type="button" aria-disabled="true" aria-describedby={why.length ? `${id}${i}` : nobody}>
              {a.name}{a.about && <span className="unseen"> {a.about}</span>}
            </button>
          ))}
        </p>
        <div id={`${id}${i}`} className="small">{why.map((w) => <p key={w}>{w}</p>)}</div>
      </div>
    )
  })
}

/** One signed decision: what was said, by which role and when, and whether it counts. Never who. here: the table whose page this is on. */
export function DecisionCard({ d, here, nobody }: { d: Decision; here?: string; nobody?: string }) {
  const open = d.tables.filter((t) => t.id !== here)
  const about = `the ${d.kind.toLowerCase()} for ${d.about}`
  const actions: Action[] = [...(d.withdraw ? [{ name: 'Withdraw', about, why: d.withdraw }] : []), ...(d.again ? [{ name: 'Sign again', about, why: d.again }] : [])]
  const gone = d.state === 'withdrawn'
  return (
    <div className={d.counts ? 'said' : 'said off'}>
      <p><b>{d.kind}: {d.about}</b></p>
      {d.filled_from.length > 0 && <p>Filled from {d.filled_from.join(', ')}</p>}
      {d.words && <p>“{d.words}”</p>}
      {d.source_kind && <p>{upper(d.source_kind)}, {d.team}</p>}
      {d.until && <p>Accepted until {d.until}{d.times > 1 && `, accepted ${d.times} times`}</p>}
      <p className="muted small">
        {gone ? 'Withdrawn' : 'Signed'} by a {d.role || 'signer whose role was not recorded'} on {d.signed_on}.{' '}
        {!gone && `${upper(d.state)}${d.counts ? '' : ', so it counts for nothing'}.`}
      </p>
      {d.remarks.map((r) => <p key={r} className="small">{upper(r)}</p>)}
      {open.length > 0 && (
        <p className="buttons">{open.slice(0, 5).map((t) => <a key={t.id} className="button" href={toTable(t.id)}>Open {t.name}<span className="unseen"> in {t.model}</span></a>)}
          {open.length > 5 && <span className="muted small">and {open.length - 5} more tables</span>}</p>
      )}
      {!here && !open.length && <p className="muted small">No table's trail reaches it now.</p>}
      <Blocked actions={actions} nobody={nobody} />
    </div>
  )
}

/** A capital where a text starts with an ordinary word. A name (staging.orders, stg_orders, dbt) stays exactly as it is. */
export const upper = (text: string) => (/^(?!dbt\b)[a-z]+(?:'[a-z]+)?(?=[\s,:]|$)/.test(text) ? text[0]!.toUpperCase() + text.slice(1) : text)
export const plural = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
/** 2027-03-26 as every screen writes it: 26 Mar 2027. */
export function day(iso: string): string {
  const [year, month, date] = iso.split('-').map(Number)
  return `${date} ${MONTHS[month! - 1]} ${year}`
}

export function when(at: string): string {
  const then = new Date(at)
  const time = then.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  const today = then.toDateString() === new Date().toDateString()
  return `Read ${today ? 'today' : `on ${then.getDate()} ${MONTHS[then.getMonth()]} ${then.getFullYear()}`} at ${time}`
}
