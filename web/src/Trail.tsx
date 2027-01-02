import { useCallback, useEffect, useState } from 'react'
import { ask, asProblem, isStopped, useNewest, type Problem, type TrailAnswer } from './api'
import { Failed, plural, Title } from './parts'
import { begins, momentInZone } from './times'

// For an Admin only. Every word about what happened comes from the service; nothing here can be changed.

const NOTHING = { kind: '', first: '', last: '' }
const HEADS = ['When', 'What happened', 'Who', 'Entry']

export function Trail() {
  const [wanted, setWanted] = useState(NOTHING)
  const [start, setStart] = useState(0)
  const [found, setFound] = useState<TrailAnswer>()
  const [problem, setProblem] = useState<Problem>()
  const { kind, first, last } = wanted
  const wrong = first && last && first > last ? 'The first day is after the last one.' : ''

  const newest = useNewest()
  const load = useCallback(() => {
    if (wrong) return
    const signal = newest()
    ask<TrailAnswer>('/api/trail', { kind, first: first && begins(first), last: last && begins(last, 1), start: String(start) }, signal).then(
      (answer) => { setProblem(undefined); setFound(answer) },
      (e) => { if (!isStopped(e)) { setFound(undefined); setProblem(asProblem(e)) } })
  }, [newest, kind, first, last, start, wrong])
  useEffect(load, [load])
  const change = (to: object) => { setStart(0); setWanted({ ...wanted, ...to }) }

  const filtered = !!(kind || first || last)
  const items = found?.items ?? []
  return (
    <>
      <Title page="Audit trail">Audit trail</Title>
      <p className="muted">What happened around the decisions, newest first. It can only be read here. It never holds a name, or what somebody typed or looked at.</p>
      <form className="filters" onSubmit={(e) => e.preventDefault()}>
        <label>
          Show
          <select value={kind} onChange={(e) => change({ kind: e.target.value })}>
            <option value="">Everything</option>
            {found?.kinds.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
          </select>
        </label>
        <label>From<input type="date" value={first} aria-describedby={wrong ? 'days' : undefined} onChange={(e) => change({ first: e.target.value })} /></label>
        <label>To<input type="date" value={last} aria-describedby={wrong ? 'days' : undefined} onChange={(e) => change({ last: e.target.value })} /></label>
      </form>
      {wrong && <p id="days" className="wrong" role="alert">{wrong}</p>}
      {problem && !wrong && <Failed title="The audit trail can't be shown" problem={problem} again={load} />}
      {found && !wrong && (
        <>
          <p role="status" className="muted small shown">
            {found.total > 0 && `${items.length ? `${found.start + 1} to ${found.start + items.length} of ` : ''}${plural(found.total, 'line')}`}
            {!found.total && (filtered ? 'No line matches.' : 'Nothing was recorded yet.')}
          </p>
          {items.length > 0 && (
            <table role="table" aria-label="Audit trail">
              <thead role="rowgroup"><tr role="row">{HEADS.map((h) => <th role="columnheader" scope="col" key={h}>{h}</th>)}</tr></thead>
              <tbody role="rowgroup">
                {items.map((x, i) => (
                  <tr role="row" key={`${found.start + i} ${x.at}`}>
                    <td role="cell" data-head={HEADS[0]}>{momentInZone(x.at)}</td>
                    <td role="cell" data-head={HEADS[1]}>
                      {x.what}{x.why && `: ${x.why}`}
                      {x.since && <small>{plural(x.count, 'time')} more since {momentInZone(x.since)}</small>}
                    </td>
                    <td role="cell" data-head={HEADS[2]}>{x.who || <span className="muted">Somebody without a signer ID</span>}</td>
                    <td role="cell" data-head={HEADS[3]}>{x.entry ? <code>{x.entry}</code> : <span className="muted">None</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {found.total > found.most && (
            <p className="buttons">
              <Step on={found.start > 0} go={() => setStart(Math.max(0, found.start - found.most))}>Newer</Step>
              <Step on={found.start + found.most < found.total} go={() => setStart(found.start + found.most)}>Older</Step>
            </p>
          )}
          {found.waiting > 0 && <p className="muted small">{plural(found.waiting, 'more refusal')} {found.waiting === 1 ? 'is' : 'are'} being counted. Many of the same kind become one line.</p>}
          {found.unreadable > 0 && <p className="muted small">{plural(found.unreadable, 'line')} can't be read, and {found.unreadable === 1 ? "isn't" : "aren't"} shown.</p>}
          <p className="muted small">If this and the ledger ever disagree, the ledger is right.</p>
        </>
      )}
    </>
  )
}

function Step({ on, go, children }: { on: boolean; go: () => void; children: string }) {
  return <button type="button" aria-disabled={!on} onClick={() => { if (on) { document.querySelector('h1')?.focus(); go() } }}>{children}</button>
}
