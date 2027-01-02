import { useEffect, useState } from 'react'
import { ask, asProblem, isStopped, type DescriptionDraft, type DescriptionItem, type Problem } from './api'
import { Stands } from './Descriptions'
import { LOOKS, RISK_ICON } from './generated/core'
import { DESCRIPTIONS, toDescription } from './go'
import { Blocked, Failed, Icon, moment, momentDay, Title, upper, Working, Yours } from './parts'

const YES = LOOKS['Traced']!.icon
const NO = LOOKS['Broken chain']!.icon

/** One item: what the model says now, the draft beside what it is based on, and what can be done with it. */
export function Description({ id }: { id: string }) {
  const [item, setItem] = useState<DescriptionItem>()
  const [problem, setProblem] = useState<Problem>()
  const [tries, setTries] = useState(0)
  useEffect(() => {
    const stop = new AbortController()
    ask<DescriptionItem>(`/api/descriptions/items/${encodeURIComponent(id)}`, {}, stop.signal).then(
      (found) => { setProblem(undefined); setItem(found) },
      (e) => { if (!isStopped(e)) { setItem(undefined); setProblem(asProblem(e)) } })
    return () => stop.abort()
  }, [id, tries])

  return (
    <>
      <p className="way"><a href={DESCRIPTIONS}>Back to the list</a>{item?.next && <span>{item.place && <span className="muted">{item.place}</span>} <a href={toDescription(item.next)}>Next to describe</a></span>}</p>
      {problem?.gone ? (
        <>
          <Title page="Not here">This item isn't here</Title>
          <p className="card">{problem.message}</p>
        </>
      ) : <Title page={item?.name ?? 'Description'}>{item?.name ?? 'Description'}</Title>}
      <Working on={!item && !problem} what="Reading the model…" />
      {problem && !problem.gone && <Failed title="This item couldn't be read" problem={problem} again={() => setTries(tries + 1)} />}
      {item && <Item item={item} />}
    </>
  )
}

function Item({ item }: { item: DescriptionItem }) {
  return (
    <>
      <p className="facts">
        <Stands as={item.group}>{item.said}</Stands>
        <span>{upper(item.kind)}{item.table && ` in ${item.table}`}, {item.model}</span>
        {item.facts.map((f) => <span key={f} className="muted">{f}</span>)}
      </p>
      {item.why && <p className="muted">{item.why}.</p>}
      <Yours of={item} />
      <div className="texts">
        <section className="card">
          <h2>In the model now</h2>
          {item.now ? <p className="text">{item.now}</p> : <p className="muted">Nothing</p>}
        </section>
        {item.signed && (
          <section className="card">
            <h2>Signed</h2>
            {item.signed.text && <p className="text">{item.signed.text}</p>}
            <p className="muted small">By the {item.signed.role} on {item.signed.on}.{item.signed.guess && ' It was a best guess.'}</p>
          </section>
        )}
      </div>
      {item.rejected && <section className="card"><h2>The last draft was rejected</h2><p className="muted small">On {moment(item.rejected.when)}</p><p className="text">{item.rejected.reason}</p></section>}
      {item.drafted && <Draft draft={item.drafted} />}
      {!item.drafted && item.group === 'needs' && !item.rejected && <p className="card">There is no draft for this yet.</p>}
      {item.off && <section className="card"><h2>What can be done</h2><Blocked actions={item.cant.map((name) => ({ name, why: [item.off] }))} /></section>}
    </>
  )
}

/** A draft is never shown without where it comes from, and a best guess says so before its text. */
export function Draft({ draft: d }: { draft: DescriptionDraft }) {
  if (d.unread) return <section className="card unread"><h2>Draft</h2><p>{upper(d.unread)}</p></section>
  return (
    <>
      <section className="card">
        <h2>Draft</h2>
        {d.guess && <p className="guess"><Icon path={RISK_ICON} /><span><b>Best guess.</b> {d.nothing_cited}</span></p>}
        <p className="text said">{d.text}</p>
        {d.edited && <p className="small">{d.first ? <>Somebody changed the wording. {d.by}'s first draft: <span className="text">{d.first}</span></> : `Somebody changed ${d.by}'s wording.`}</p>}
        <p className="muted small">Made by {d.by} ({d.ai}) on {moment(d.when)}.</p>
        {d.earlier && <p><b>This draft was made earlier, on {momentDay(d.when)}, for the model {d.earlier}.</b></p>}
      </section>
      <div className="pair">
        <section className="card">
          <h2>What it is based on</h2>
          {d.guess ? <p>Nothing was cited.</p> : d.sources.map((s) => (
            <div key={s.kind + s.name + s.where} className="said">
              <h3>{s.kind}{s.name && `: ${s.name}`}</h3>
              <p className="text">“{s.text}”</p>
              <p className="muted small">{s.used_for && <>Used for: {s.used_for}. </>}{s.where && <>From {s.where}.</>}</p>
            </div>
          ))}
          {d.conflicts.length > 0 && <><h3>{d.by} noted that sources disagree</h3><ul>{d.conflicts.map((c) => <li key={c}>{c}</li>)}</ul></>}
          <details>
            <summary>What was sent to {d.by}</summary>
            <ul>{d.sent.map((s) => <li key={s}>{s}</li>)}</ul>
            <p>{d.never_sent}</p>
            {d.not_known && <p className="muted">{d.not_known}</p>}
          </details>
        </section>
        <section className="card">
          <h2>Checks</h2>
          <ul className="checks">
            {d.checks.map((c) => <li key={c.words} className={c.ok ? 'ok' : 'not'}><Icon path={c.ok ? YES : NO} /><span><span className="unseen">{c.ok ? 'Passed: ' : 'Not passed: '}</span>{upper(c.words)}</span></li>)}
          </ul>
          {d.warnings.length > 0 && <><h3>To look at</h3><ul>{d.warnings.map((w) => <li key={w}>{upper(w)}</li>)}</ul></>}
        </section>
      </div>
    </>
  )
}
