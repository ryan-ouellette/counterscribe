import { useCallback, useEffect, useRef, useState } from 'react'
import { ask, isStopped, words, type List, type Model, type Models, type Table } from './api'
import { ACCEPTED_ICON, FILTERS } from './generated/core'
import { Failed, Icon, plural, Status, when } from './parts'

const FILTER_WORDS: Record<string, string> = { all: 'All', attention: 'Needs attention', accepted: 'Accepted as an exception' }

export function Coverage() {
  const [models, setModels] = useState<Models>()
  const [problem, setProblem] = useState('')
  const [picked, setPicked] = useState('')
  const [status, setStatus] = useState('all')
  const [text, setText] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const find = useRef<HTMLInputElement>(null)

  // again: work lineage out now. Without it, the numbers of the newest reading.
  const load = useCallback((again: boolean, signal?: AbortSignal) => {
    setModels(undefined) // old numbers never stay up as if they were current
    setProblem('')
    ask<Models>('/api/lineage/models', again ? { again: 'true' } : {}, signal).then(setModels, (e) => isStopped(e) || setProblem(words(e)))
  }, [])
  useEffect(() => {
    const stop = new AbortController()
    load(true, stop.signal)
    return () => stop.abort()
  }, [load])
  // the button that was pressed goes away, so the keyboard's place moves to the heading
  const readAgain = () => { heading.current?.focus(); load(true) }
  const otherReading = useCallback(() => load(false), [load])

  const model = models?.items.find((m) => m.id === picked) ?? models?.items[0]
  return (
    <>
      <div className="title">
        <h1 ref={heading} tabIndex={-1}>Coverage</h1>
        {models && <p className="muted">{when(models.read_at)} <button type="button" className="quiet" onClick={readAgain}>Read again</button></p>}
      </div>
      <p className="muted">Where each Power BI table's data comes from, and where the trail stops.</p>
      <p role="status" className={models || problem ? 'unseen' : 'card'}>{models || problem ? '' : 'Working out lineage…'}</p>
      {problem && <Failed title="Lineage couldn't be worked out" problem={problem} again={readAgain} />}
      {models && !model && <p className="card">No models are set up for lineage. Add one under <code>model_source.folders</code>.</p>}
      {models && model && (
        <>
          <form className="filters" onSubmit={(e) => e.preventDefault()}>
            <label>
              Model
              <select value={model.id} onChange={(e) => setPicked(e.target.value)}>
                <Choices title="Model files" models={models.items.filter((m) => !m.scanned)} />
                <Choices title="Scanned models (Service)" models={models.items.filter((m) => m.scanned)} />
              </select>
            </label>
            <label>
              Status
              <select value={status} onChange={(e) => setStatus(e.target.value)}>
                {FILTERS.map((f) => <option key={f} value={f}>{FILTER_WORDS[f] ?? f}</option>)}
              </select>
            </label>
            <label>
              Find
              <input ref={find} type="search" value={text} maxLength={200} autoComplete="off" onChange={(e) => setText(e.target.value)} />
            </label>
          </form>
          <Summary model={model} scan={models.scan} />
          <Tables key={models.read} model={model} read={models.read} status={status} text={text} otherReading={otherReading}
            clear={() => { setStatus('all'); setText(''); find.current?.focus() }} />
          {models.notes.map((note) => <p key={note} className="muted small">Note: {note}</p>)}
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
      <p className="muted small">{model.scanned ? `From the ${scan}` : 'From the model files on disk'}</p>
      <ul className="counts">
        {model.counts.map((c) => <li key={c.status}><Status status={c.status} count={c.tables} /></li>)}
        <li><span className="status plain"><Icon path={ACCEPTED_ICON} />Accepted<b>{model.accepted}</b></span></li>
      </ul>
      {model.by_owner > 0 && <p className="small">{plural(model.by_owner, 'table')} passed because an owner declared the source.</p>}
      {model.accepted > 0 && <p className="small">An accepted table still counts as needing attention.</p>}
    </section>
  )
}

interface Wanted { model: Model; read: string; status: string; text: string; otherReading: () => void; clear: () => void }

function Tables({ model, read, status, text, otherReading, clear }: Wanted) {
  const [list, setList] = useState<List<Table>>()
  const [problem, setProblem] = useState('')
  const [tries, setTries] = useState(0)

  const get = useCallback((start: number, signal?: AbortSignal) =>
    ask<List<Table>>('/api/lineage/tables', { model: model.id, status, text, start: String(start) }, signal), [model.id, status, text])

  useEffect(() => {
    const stop = new AbortController()
    setProblem('')
    // a short wait, so typing a word asks once
    const wait = setTimeout(() => get(0, stop.signal).then(
      (found) => (found.read === read ? setList(found) : otherReading()),
      (e) => { if (!isStopped(e)) { setList(undefined); setProblem(words(e)) } }), text ? 200 : 0)
    return () => { clearTimeout(wait); stop.abort() }
  }, [get, read, text, tries, otherReading])

  const more = () => get(list!.next!).then(
    (found) => (found.read === read ? setList({ ...found, items: [...list!.items, ...found.items] }) : otherReading()),
    (e) => { setList(undefined); setProblem(words(e)) })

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
      {list?.next != null && <button type="button" onClick={more}>Show more</button>}
    </>
  )
}

function TableRow({ t }: { t: Table }) {
  const accepted = t.attention && t.decision
  return (
    <tr role="row">
      <th role="rowheader" scope="row">{t.table}</th>
      <td role="cell" data-head="Status"><Status status={t.status} /></td>
      <td role="cell" data-head="Stops at">
        {t.stops_at.map((s) => <span key={s} className="place">{s}</span>)}
        {t.comes_from && <span className="muted">Doesn't stop. Comes from {t.comes_from}</span>}
        <small>{t.status === "Couldn't check" ? `Couldn't check: ${t.reason}` : t.reason}</small>
      </td>
      <td role="cell" data-head="Owner">{t.owner}</td>
      <td role="cell" data-head="Decision">
        {t.decision && <span className="decision">{accepted && <Icon path={ACCEPTED_ICON} />}{t.decision[0]!.toUpperCase() + t.decision.slice(1)}</span>}
        {t.not_counted.map((n) => <span key={n} className="decision">{n[0]!.toUpperCase() + n.slice(1)}</span>)}
        {!t.decision && !t.not_counted.length && <span className="muted">None</span>}
      </td>
    </tr>
  )
}
