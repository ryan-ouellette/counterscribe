import { useCallback, useEffect, useRef, useState } from 'react'
import { asProblem, isStopped, read, useNewest, type List, type Model, type Models, type Problem, type Table } from './api'
import { ACCEPTED_ICON, FILTERS } from './generated/core'
import { toMap, toTable } from './go'
import { Failed, Icon, plural, Status, Title, upper, Working, Yours } from './parts'
import { local } from './times'

const FILTER_WORDS: Record<string, string> = { all: 'All', attention: 'Needs attention', accepted: 'Accepted as an exception' }

/** What Coverage was asked to show. It is kept in memory only: a search text can be a name, so it never goes in the address. */
export interface Wanted { model: string; status: string; text: string }
export const EVERYTHING: Wanted = { model: '', status: 'all', text: '' }

export function Coverage({ wanted, setWanted }: { wanted: Wanted; setWanted: (w: Wanted) => void }) {
  const [models, setModels] = useState<Models>()
  const [problem, setProblem] = useState<Problem>()
  const { status, text } = wanted
  const find = useRef<HTMLInputElement>(null)

  // again: work lineage out now. Without it, the numbers of the newest reading.
  const newest = useNewest()
  const load = useCallback((again: boolean) => {
    setModels(undefined) // old numbers never stay up as if they were current
    setProblem(undefined)
    read<Models>('/api/lineage/models', {}, again, newest()).then(
      (found) => { setProblem(undefined); setModels(found) },
      (e) => { if (!isStopped(e)) { setModels(undefined); setProblem(asProblem(e)) } })
  }, [newest])
  useEffect(() => load(false), [load])
  const readAgain = () => load(true)
  const otherReading = useCallback(() => load(false), [load])

  const model = models?.items.find((m) => m.id === wanted.model) ?? models?.items[0]
  return (
    <>
      <Title page="Coverage" readAt={models?.read_at} readAgain={readAgain}>Coverage</Title>
      <p className="muted">Where each Power BI table's data comes from, and where the trail stops.</p>
      <Working on={!models && !problem} />
      {problem && <Failed title="Lineage couldn't be worked out" problem={problem} again={readAgain} />}
      <Yours of={models} />
      {models && !model && !models.no_models && <p className="card">No models are set up for lineage. Add one under <code>model_source.folders</code>.</p>}
      {models && model && (
        <>
          <form className="filters" onSubmit={(e) => e.preventDefault()}>
            <label>
              Model
              <select value={model.id} onChange={(e) => setWanted({ ...wanted, model: e.target.value })}>
                <Choices title="Model files" models={models.items.filter((m) => !m.scanned)} />
                <Choices title="Scanned models (Service)" models={models.items.filter((m) => m.scanned)} />
              </select>
            </label>
            <label>
              Status
              <select value={status} onChange={(e) => setWanted({ ...wanted, status: e.target.value })}>
                {FILTERS.map((f) => <option key={f} value={f}>{FILTER_WORDS[f] ?? f}</option>)}
              </select>
            </label>
            <label>
              Find
              <input ref={find} type="search" value={text} maxLength={200} autoComplete="off" onChange={(e) => setWanted({ ...wanted, text: e.target.value })} />
            </label>
          </form>
          <Summary model={model} scan={models.scan} />
          <Tables key={models.read} model={model} at={models.read} status={status} text={text} otherReading={otherReading}
            clear={() => { setWanted({ ...wanted, status: 'all', text: '' }); find.current?.focus() }} />
          {models.notes.map((note) => <p key={note} className="muted small">Note: {local(note)}</p>)}
        </>
      )}
    </>
  )
}

function Choices({ title, models }: { title: string; models: Model[] }) {
  if (!models.length) return null
  return (
    <optgroup label={title}>
      {models.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.attention ? `${m.attention} of ${m.tables} need attention` : 'none need attention'})</option>)}
    </optgroup>
  )
}

function Summary({ model, scan }: { model: Model; scan: string }) {
  return (
    <section className="card" aria-labelledby="model">
      <h2 id="model">{model.name}: {plural(model.tables, 'table')}, {model.attention || 'none'} need{model.attention === 1 ? 's' : ''} attention</h2>
      <p className="muted small">{model.scanned ? `From the ${local(scan)}` : 'From the model files on disk'}</p>
      <ul className="counts">
        {model.counts.map((c) => <li key={c.status}><Status status={c.status} count={c.tables} /></li>)}
        <li><span className="status plain"><Icon path={ACCEPTED_ICON} />Accepted<b>{model.accepted}</b></span></li>
      </ul>
      {model.by_owner > 0 && <p className="small">{plural(model.by_owner, 'table')} passed because an owner declared the source.</p>}
      {model.accepted > 0 && <p className="small">An accepted table still counts as needing attention.</p>}
      <p className="small"><a href={toMap(model.id)}>See its map</a></p>
    </section>
  )
}

interface Listed { model: Model; at: string; status: string; text: string; otherReading: () => void; clear: () => void }

function Tables({ model, at, status, text, otherReading, clear }: Listed) {
  // signal: cancelled once the filters ask for another list, and with it whatever Show more is still waiting for
  const [found, setFound] = useState<{ about: string; list?: List<Table> & { signal: AbortSignal }; problem?: Problem }>()
  const [tries, setTries] = useState(0)
  // Rows are kept with what they are about: another model or status never shows the old ones under its name. Typing in Find may, until the new ones come.
  const about = JSON.stringify([model.id, status])
  const { list, problem } = found?.about === about ? found : {}

  const get = useCallback((start: number, signal?: AbortSignal) =>
    read<List<Table>>('/api/lineage/tables', { model: model.id, status, text, start: String(start) }, false, signal), [model.id, status, text])

  useEffect(() => {
    const stop = new AbortController()
    let mine = true // a list that comes after another was asked for is never kept, however it ends
    setFound((now) => (now?.problem ? undefined : now))
    // a short wait, so typing a word asks once
    const wait = setTimeout(() => get(0, stop.signal).then(
      (list) => { if (!mine) return; if (list.read === at) setFound({ about, list: { ...list, signal: stop.signal } }); else otherReading() },
      (e) => { if (mine && !isStopped(e)) setFound({ about, problem: asProblem(e) }) }), text ? 200 : 0)
    return () => { mine = false; clearTimeout(wait); stop.abort() }
  }, [get, about, at, text, tries, otherReading])

  const more = (to: NonNullable<typeof list>) => get(to.next!, to.signal).then(
    (next) => {
      if (next.read !== at) return otherReading()
      setFound((now) => (now?.list === to ? { about, list: { ...next, items: [...to.items, ...next.items], signal: to.signal } } : now))
    },
    (e) => { if (!isStopped(e)) setFound((now) => (now?.list === to ? { about, problem: asProblem(e) } : now)) })

  if (problem) return <Failed title="The tables couldn't be listed" problem={problem} again={() => setTries(tries + 1)} />
  return (
    <>
      <p role="status" className="muted small shown">{list ? (list.total ? `${plural(list.total, 'table')} shown` : '') : 'Listing the tables…'}</p>
      {list && !list.total && <p className="card empty" role="status">No table matches. <button type="button" onClick={clear}>Clear filters</button></p>}
      {list && list.total > 0 && (
        // the roles are written out because a narrow window shows the rows as cards, and that would hide them from a screen reader
        <table role="table" aria-label={`Tables of ${model.name}`}>
          <thead role="rowgroup">
            <tr role="row">{['Table', 'Status', 'Stops at', 'Owner', 'Decision'].map((h) => <th role="columnheader" scope="col" key={h}>{h}</th>)}</tr>
          </thead>
          <tbody role="rowgroup">{list.items.map((t) => <TableRow key={t.id} t={t} />)}</tbody>
        </table>
      )}
      {list?.next != null && <button type="button" onClick={() => more(list)}>Show more</button>}
    </>
  )
}

function TableRow({ t }: { t: Table }) {
  const accepted = t.attention && t.decision
  return (
    <tr role="row">
      <th role="rowheader" scope="row"><a href={toTable(t.id)}>{t.table}</a></th>
      <td role="cell" data-head="Status"><Status status={t.status} /></td>
      <td role="cell" data-head="Stops at">
        {t.stops_at.map((s) => <span key={s} className="place">{s}</span>)}
        {t.comes_from && <span className="muted">Doesn't stop. Comes from {t.comes_from}</span>}
        <small>{t.status === "Couldn't check" ? `Couldn't check: ${local(t.reason)}` : upper(local(t.reason))}</small>
      </td>
      <td role="cell" data-head="Owner">{t.owner}</td>
      <td role="cell" data-head="Decision">
        {t.decision && <span className="decision">{accepted && <Icon path={ACCEPTED_ICON} />}{upper(t.decision)}</span>}
        {t.not_counted.map((n) => <span key={n} className="decision">{upper(n)}</span>)}
        {!t.decision && !t.not_counted.length && <span className="muted">None</span>}
      </td>
    </tr>
  )
}
