import { useCallback, useEffect, useRef, useState } from 'react'
import { ask, asProblem, isStopped, type Described, type DescriptionsAnswer, type Problem } from './api'
import { AskForDrafts } from './Asking'
import { LOOKS, RISK_ICON } from './generated/core'
import { toDescription, toTogether } from './go'
import { momentDay } from './times'
import { Failed, Icon, plural, Title, upper, Working, Yours } from './parts'

/** What the list was asked to show. In memory only, as on Coverage: a search text can be a name. */
export interface Listed { model: string; show: string; kind: string; text: string }
export const NEEDS: Listed = { model: '', show: 'needs', kind: 'all', text: '' }
const SHOWS: [string, string][] = [['needs', 'Needs a description'], ['drafted', 'Has a draft'], ['unsigned', 'Has one, nobody signed it here'], ['waiting', 'Signed, not in the model yet'],
  ['signed', 'Signed and in the model'], ['look', 'Needs a look'], ['all', 'All']]
const KINDS: [string, string][] = [['all', 'All'], ['table', 'Tables'], ['column', 'Columns'], ['measure', 'Measures']]

/** How a description or a draft stands: always an icon and words, never color alone. */
const LOOK: Record<string, [string, string]> = {
  needs: ['broken', LOOKS['Broken chain']!.icon], unsigned: ['none', LOOKS['No source']!.icon], waiting: ['declared', LOOKS['Declared source']!.icon],
  signed: ['traced', LOOKS['Traced']!.icon], look: ['unknown', LOOKS["Couldn't check"]!.icon],
  written: ['declared', LOOKS['Traced']!.icon], ready: ['declared', LOOKS['Traced']!.icon], guess: ['partly', RISK_ICON], work: ['unknown', LOOKS["Couldn't check"]!.icon], rejected: ['none', LOOKS['Broken chain']!.icon],
}
export function Stands({ as, children }: { as: string; children: string }) {
  const [look, icon] = LOOK[as]!
  return <span className={`status look-${look}`}><Icon path={icon} />{children}</span>
}

export function Descriptions({ wanted, setWanted }: { wanted: Listed; setWanted: (w: Listed) => void }) {
  const [found, setFound] = useState<{ about: string; answer?: DescriptionsAnswer; problem?: Problem }>()
  const [tries, setTries] = useState(0)
  const find = useRef<HTMLInputElement>(null)
  const { model, show, kind, text } = wanted
  // Typing in Find may keep the rows until the new ones come. Another model, status or kind never shows the old ones under its name.
  const about = JSON.stringify([model, show, kind, tries])
  const { answer, problem } = found?.about === about ? found : {}
  const choices = answer ?? found?.answer

  const get = useCallback((start: number, signal?: AbortSignal) => ask<DescriptionsAnswer>('/api/descriptions', { model, show, kind, text, start: String(start) }, signal), [model, show, kind, text])
  useEffect(() => {
    const stop = new AbortController()
    let mine = true
    const wait = setTimeout(() => get(0, stop.signal).then(
      (answer) => { if (mine) setFound({ about, answer }) },
      (e) => { if (mine && !isStopped(e)) setFound({ about, problem: asProblem(e) }) }), text ? 200 : 0)
    return () => { mine = false; clearTimeout(wait); stop.abort() }
  }, [get, about, text])
  const more = (to: DescriptionsAnswer) => get(to.next!).then(
    (next) => setFound((now) => (now?.answer === to ? { about, answer: { ...next, items: [...to.items, ...next.items] } } : now)),
    (e) => setFound((now) => (now?.answer === to ? { about, problem: asProblem(e) } : now)))

  // A draft came while somebody reads the list: the rows stay until the new ones are there
  const fresh = () => void get(0).then((answer) => setFound((now) => (now?.about === about ? { about, answer } : now)), () => {})
  const readAgain = () => setTries(tries + 1)
  const this_one = choices?.models.find((m) => m.id === (model || choices.model))
  return (
    <>
      <Title page="Descriptions" readAt={answer?.read_at} readAgain={readAgain}>Descriptions</Title>
      <p className="muted">What each table, column and measure of a Power BI model means, and who still has to say so.</p>
      <Working on={!choices && !problem} what="Reading the models…" />
      {problem && <Failed title="The descriptions couldn't be read" problem={problem} again={() => (problem.gone ? setWanted(NEEDS) : readAgain())} />}
      <Yours of={answer} />
      {answer?.problem && <p className="card failed">Couldn't check every model: {answer.problem}</p>}
      {answer && answer.gone > 0 && <p className="muted small">{plural(answer.gone, 'signed description')} {answer.gone === 1 ? 'is' : 'are'} for something that isn't in a model any more. sign.py status lists them.</p>}
      {choices && !choices.models.length && !choices.no_models && <p className="card">No models are set up. Add one under <code>model_source.folders</code>.</p>}
      {choices && this_one && !problem && (
        <>
          <form className="filters" onSubmit={(e) => e.preventDefault()}>
            <label>Model
              <select value={this_one.id} onChange={(e) => setWanted({ ...wanted, model: e.target.value })}>
                {choices.models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </select>
            </label>
            <Pick label="Show" value={show} of={SHOWS} pick={(show) => setWanted({ ...wanted, show })} />
            <Pick label="Kind" value={kind} of={KINDS} pick={(kind) => setWanted({ ...wanted, kind })} />
            <label>Find
              <input ref={find} type="search" value={text} maxLength={200} autoComplete="off" onChange={(e) => setWanted({ ...wanted, text: e.target.value })} />
            </label>
          </form>
          {this_one.unread ? <p className="card unread">This model couldn't be read: {this_one.unread}</p> : (
            <section className="card" aria-label={`${this_one.name} in numbers`}>
              <h2>{this_one.name}</h2>
              <ul className="counts">{this_one.counts.map((c) => <li key={c.group}><Stands as={c.group}>{`${c.items} · ${c.said}`}</Stands></li>)}</ul>
            </section>
          )}
          {answer?.ask && <AskForDrafts key={this_one.id} of={answer.ask} more={fresh} />}
          {answer && <MadeEarlier of={answer.made_earlier} />}
          {answer?.together && <p className="buttons"><a className="button" href={toTogether(answer.together)}>Sign several at once</a></p>}
          <p role="status" className="muted small shown">{answer ? (answer.total ? `${plural(answer.total, 'item')} shown` : '') : 'Listing the items…'}</p>
          {answer && !answer.total && !this_one.unread && (
            <p className="card empty" role="status">
              {show === 'needs' && kind === 'all' && !text ? 'Everything in this model has a description.' : 'Nothing matches.'}{' '}
              <button type="button" onClick={() => { setWanted({ ...wanted, model: this_one.id, show: 'all', kind: 'all', text: '' }); find.current?.focus() }}>Show all</button>
            </p>
          )}
          {answer && answer.total > 0 && <List of={this_one.name} items={answer.items} />}
          {answer?.next != null && <button type="button" onClick={() => more(answer)}>Show more</button>}
        </>
      )}
    </>
  )
}

/** Said above the list too, so nobody takes one for an answer of today. */
function MadeEarlier({ of }: { of: DescriptionsAnswer['made_earlier'] }) {
  if (!of.length) return null
  const by = [...new Set(of.map((x) => x.by))].join(' and ')
  const days = [...new Set(of.map((x) => momentDay(x.when)))]
  return <p className="card"><b>{plural(of.length, 'draft')} here {of.length === 1 ? 'was' : 'were'} made earlier:</b> {by}, {days.join(' and ')}. Not asked now.</p>
}

function Pick({ label, value, of, pick }: { label: string; value: string; of: [string, string][]; pick: (v: string) => void }) {
  return <label>{label}<select value={value} onChange={(e) => pick(e.target.value)}>{of.map(([id, words]) => <option key={id} value={id}>{words}</option>)}</select></label>
}

function List({ of, items }: { of: string; items: Described[] }) {
  return (
    <table role="table" aria-label={`Items of ${of}`}>
      <thead role="rowgroup"><tr role="row">{['Item', 'Kind', 'Description', 'Draft'].map((h) => <th role="columnheader" scope="col" key={h}>{h}</th>)}</tr></thead>
      <tbody role="rowgroup">
        {items.map((i, n) => (
          <tr role="row" key={i.id || n}>
            <th role="rowheader" scope="row">{i.id ? <a href={toDescription(i.id)}>{i.name}</a> : i.name}</th>
            <td role="cell" data-head="Kind">{upper(i.kind)}{i.kind !== 'table' && i.table && <small>in {i.table}</small>}</td>
            <td role="cell" data-head="Description"><Stands as={i.group}>{i.said}</Stands>{i.why && <small>{i.why}</small>}</td>
            <td role="cell" data-head="Draft">{i.draft === 'none' ? <span className="muted">{i.draft_said || 'None needed'}</span> : <Stands as={i.draft}>{i.draft_said}</Stands>}{i.earlier && <small>Made earlier: {i.earlier.by}, {momentDay(i.earlier.when)}. Not asked now.</small>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
