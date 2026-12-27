import { LOOKS } from './generated/core'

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

/** What is shown in place of results that couldn't be worked out. */
export function Failed({ title, problem, again }: { title: string; problem: string; again: () => void }) {
  return (
    <div className="card failed" role="alert">
      <h2>{title}</h2>
      <p className="problem">{problem}</p>
      <button type="button" onClick={again}>Try again</button>
    </div>
  )
}

export const plural = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`

export function when(at: string): string {
  const then = new Date(at)
  const time = then.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  const today = then.toDateString() === new Date().toDateString()
  return `Read ${today ? 'today' : `on ${then.toLocaleDateString([], { day: 'numeric', month: 'long' })}`} at ${time}`
}
