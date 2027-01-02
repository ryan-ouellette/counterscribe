import { useEffect, useId, useState } from 'react'
import { useRead, type TablePage as Page } from './api'
import { Decide } from './Decide'
import { cardOf, NOTHING_WRITTEN, useDeciding, type Forms, type Way } from './deciding'
import { DecisionCard } from './DecisionCard'
import { COVERAGE, takeProving, takeWanted, toMap } from './go'
import { ACCEPTED_ICON } from './generated/core'
import { Unread } from './Map'
import { Failed, Icon, Nobody, Status, Title, upper, Working, Yours } from './parts'
import { Picture } from './Picture'
import { Result } from './Steps'
import { local } from './times'

export function TablePage({ id }: { id: string }) {
  const { answer: t, before, problem, readAgain } = useRead<Page>(`/api/lineage/tables/${encodeURIComponent(id)}`)
  const [forms, setForms] = useState<Forms>(NOTHING_WRITTEN) // kept here, so reading again never loses what someone wrote
  const [written, setWritten] = useState<{ way: Way; decision: string }>()
  const name = problem?.gone ? 'Table' : (t ?? before)?.table ?? (problem && 'Table')
  const about = written?.way.done === 'signed' && (t ?? before)?.signed.find((d) => d.id === written.decision) // only where somebody proved it: the service then says which it was
  return (
    <>
      <p><a href={COVERAGE}>{problem?.gone ? 'Back to Coverage' : 'Coverage'}</a>{t && <> / <a href={toMap(t.model_id)}>{t.model}</a></>}</p>
      {name && <Title page="Table" readAt={t?.read_at} readAgain={() => { setWritten(undefined); readAgain() }}>{name}</Title>}
      {written && (
        <Result title={`${upper(written.way.done)}.`}>
          {about && `The ${about.kind.toLowerCase()} for ${about.about}. `}
          {t ? `${t.table} is now: ${[t.status, t.decision].filter(Boolean).join(', ')}.` : problem ? "Its new status couldn't be worked out." : 'Working out its new status…'}
        </Result>
      )}
      <Working on={!t && !problem} />
      {problem && <Failed title={problem.gone ? "This table isn't here" : "Lineage couldn't be worked out"} problem={problem} again={readAgain} />}
      <Yours of={t} />
      {t && <Shown t={t} forms={forms} setForms={setForms} started={() => setWritten(undefined)} written={about ? about.id : ''}
        done={(way, decision) => { setForms(NOTHING_WRITTEN); setWritten({ way, decision }); readAgain() }} />}
    </>
  )
}

interface Showing { t: Page; forms: Forms; setForms: (f: Forms) => void; started: () => void; done: (way: Way, decision: string) => void; written: string }

function Shown(showing: Showing) {
  const { t, written } = showing
  const nobody = useId()
  const decide = useDeciding({ ...showing, cards: t.signed.map((d) => cardOf('', d.id)) })
  const back = t.signed.find((d) => d.id === written && d.here && d.withdraw?.length === 0)
  useEffect(() => {
    const which = takeProving()
    if (which) void decide.comeBack(which)
    const decision = takeWanted(t.id)
    if (decision) void decide.again(decision)
  }, []) // once, when the page opens: a press on Decisions asked for it
  return (
    <>
      {back && <p className="buttons"><button type="button" onClick={() => decide.withdraw(cardOf('', back.id))}>Withdraw what you just signed</button></p>}
      <div className="facts">
        <Status status={t.status} />
        {t.decision && <span className="decision">{t.attention && <Icon path={ACCEPTED_ICON} />}{upper(t.decision)}</span>}
        {t.not_counted.map((n) => <span key={n} className="decision">{upper(n)}</span>)}
        <span>Owner: <b>{t.owner}</b></span>
      </div>
      {t.picture ? <Picture picture={t.picture} title="Where it comes from, and what uses it" /> : <Unread name={t.table} why={t.unread} />}
      <div className="pair">
        <section className="card">
          <h2>Why</h2>
          {t.why.map((w) => <p key={w}>{upper(local(w))}</p>)}
          {t.sources.length > 0 && <p className="muted small">Comes from: {t.sources.join(', ')}</p>}
          {t.remarks.map((r) => <p key={r} className="muted small">{upper(local(r))}</p>)}
        </section>
        <section className="card">
          <h2>Used by</h2>
          <p>{t.matters}</p>
          {t.uses.length > 0 && (
            <details>
              <summary>What was counted</summary>
              {t.uses.map((u) => <div key={u.words}><p className="small">{u.words}</p>{u.items.length > 0 && <ul className="small">{u.items.map((x) => <li key={x}>{x}</li>)}</ul>}</div>)}
            </details>
          )}
        </section>
      </div>
      <section className="card">
        <h2>Decide</h2>
        {t.nobody && <Nobody id={nobody} why={t.nobody} />}
        {t.cant_accept && <p>{t.cant_accept}</p>}
        <Decide t={t} on={decide} nobody={nobody} />
      </section>
      {t.signed.length > 0 && (
        <section className="card">
          <h2>What an owner decided</h2>
          {t.signed.map((d) => <DecisionCard key={d.id} d={d} on={decide} here={t.id} nobody={nobody} again={() => decide.again(d.id)} />)}
        </section>
      )}
      <div className="pair">
        <section className="card">
          <h2>To do</h2>
          {t.todo.length ? t.todo.map((x) => <p key={x} className="problem">{local(x)}</p>) : <p>Nothing to do.</p>}
          {t.in_settings.length > 0 && <details><summary>Settings that would also do it</summary>{t.in_settings.map((x) => <p key={x} className="problem">{local(x)}</p>)}</details>}
        </section>
        {t.built.length > 0 && (
          <section className="card">
            <h2>What built it?</h2>
            {t.built.map((b) => (
              <div key={b.name}>
                <h3>{b.name}</h3>
                <dl>{b.answers.map((a) => <div key={a.question}><dt>{a.question}</dt><dd><b>{local(a.answer)}</b>{a.why && `: ${local(a.why)}`}</dd></div>)}</dl>
                {b.maybe && <p className="muted small">{upper(local(b.maybe))}</p>}
              </div>
            ))}
          </section>
        )}
      </div>
    </>
  )
}
