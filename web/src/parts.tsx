import { createContext, useContext, useEffect, useId, useRef, type ReactNode } from 'react'
import { asProblem, type Problem, type Read } from './api'
import { hasMoved } from './go'
import { LOOKS, NAME } from './generated/core'

export function Icon({ path }: { path: string }) {
  return (
    <svg className="icon" viewBox="0 0 12 12" aria-hidden="true">
      <path d={path} />
    </svg>
  )
}

/** Two arrows: something became something else. */
export const CHANGED_ICON = 'M1.5 4H10M7.5 1.5 10 4 7.5 6.5M10.5 8.5H2M4.5 6 2 8.5 4.5 11'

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

/** What a screen says to somebody who can't see everything. */
export function Yours({ of }: { of?: Pick<Read, 'only_yours' | 'no_models'> }) {
  if (of?.no_models) return <p className="card">{of.no_models}</p>
  return of?.only_yours ? <p className="muted small">{of.only_yours}</p> : null
}

/** Said once, while the screen is worked out. */
export function Working({ on, what = 'Working out lineage…' }: { on: boolean; what?: string }) {
  return <p role="status" className={on ? 'card' : 'unseen'}>{on ? what : ''}</p>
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

/** Whether people sign in here. Then why nobody can sign is about the person reading it. */
export const People = createContext(false)

/** Why nobody can sign, said once on a screen. id: what each button that can't be used points to. */
export function Nobody({ id, why, className }: { id: string; why: string; className?: string }) {
  return <p id={id} className={className}>{useContext(People) ? "You can't" : 'Nobody can'} sign: {why}</p>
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
        <div id={`${id}${i}`} className="small">{why.map((w) => <p key={w}>{local(w)}</p>)}</div>
      </div>
    )
  })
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

// Times are kept and sent in UTC. Every one is shown in the time zone of the person looking, and only here
const clock = (then: Date) => then.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
const dayOf = (then: Date) => `${then.getDate()} ${MONTHS[then.getMonth()]} ${then.getFullYear()}`
const known = (at: string) => !Number.isNaN(new Date(at).getTime())
/** 26 Mar 2027 at 5:48 PM, and the day alone. Nearly midnight, the day can be another one than in UTC. */
export const moment = (at: string) => (known(at) ? `${dayOf(new Date(at))} at ${clock(new Date(at))}` : "a day that isn't known")
export const momentDay = (at: string) => (known(at) ? dayOf(new Date(at)) : "a day that isn't known")
export function when(at: string): string {
  const then = new Date(at)
  return then.toDateString() === new Date().toDateString() ? `Read today at ${clock(then)}` : `Read on ${moment(at)}`
}
/** When a day begins for the person looking, or the day so many after it, in UTC as the service keeps its times. A day that isn't one goes as it is, and is refused. */
export function begins(date: string, after = 0): string {
  const then = new Date(`${date}T00:00:00`)
  if (Number.isNaN(then.getTime())) return date
  then.setDate(then.getDate() + after)
  return `${then.toISOString().slice(0, -5)}+00:00`
}
const IN_WORDS = new RegExp(`\\b(\\d{1,2}) (${MONTHS.join('|')}) (\\d{4}) (\\d\\d):(\\d\\d) UTC\\b`, 'g')
/** The times inside a sentence of the app's own. Never for a text that somebody wrote: that is shown as it is. */
export const local = (words: string) => words.replace(IN_WORDS, (_, date, month, year, hour, minute) => moment(new Date(Date.UTC(+year, MONTHS.indexOf(month), +date, +hour, +minute)).toISOString()))
