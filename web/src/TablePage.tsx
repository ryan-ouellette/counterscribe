import { useId } from 'react'
import { useRead, type TablePage as Page } from './api'
import { COVERAGE, toMap } from './go'
import { ACCEPTED_ICON } from './generated/core'
import { Unread } from './Map'
import { Blocked, DecisionCard, Failed, Icon, Status, Title, upper, Working } from './parts'
import { Picture } from './Picture'

export function TablePage({ id }: { id: string }) {
  const { answer: t, before, problem, readAgain } = useRead<Page>(`/api/lineage/tables/${encodeURIComponent(id)}`)
  const name = problem?.gone ? 'Table' : (t ?? before)?.table ?? (problem && 'Table')
  return (
    <>
      <p><a href={COVERAGE}>{problem?.gone ? 'Back to Coverage' : 'Coverage'}</a>{t && <> / <a href={toMap(t.model_id)}>{t.model}</a></>}</p>
      {name && <Title page="Table" readAt={t?.read_at} readAgain={readAgain}>{name}</Title>}
      <Working on={!t && !problem} />
      {problem && <Failed title={problem.gone ? 'This table is gone' : "Lineage couldn't be worked out"} problem={problem} again={readAgain} />}
      {t && <Shown t={t} />}
    </>
  )
}

function Shown({ t }: { t: Page }) {
  const nobody = useId()
  return (
    <>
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
          {t.why.map((w) => <p key={w}>{upper(w)}</p>)}
          {t.sources.length > 0 && <p className="muted small">Comes from: {t.sources.join(', ')}</p>}
          {t.remarks.map((r) => <p key={r} className="muted small">{upper(r)}</p>)}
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
        {t.nobody && <p id={nobody}>Nobody can sign: {t.nobody}</p>}
        {t.cant_accept && <p>{t.cant_accept}</p>}
        <Blocked actions={t.actions.map((a) => ({ name: a.name, why: a.why_not }))} nobody={nobody} />
      </section>
      {t.signed.length > 0 && (
        <section className="card">
          <h2>What an owner decided</h2>
          {t.signed.map((d) => <DecisionCard key={d.id} d={d} here={t.id} nobody={nobody} />)}
        </section>
      )}
      <div className="pair">
        <section className="card">
          <h2>To do</h2>
          {t.todo.length ? t.todo.map((x) => <p key={x} className="problem">{x}</p>) : <p>Nothing to do.</p>}
          {t.in_settings.length > 0 && <details><summary>Settings that would also do it</summary>{t.in_settings.map((x) => <p key={x} className="problem">{x}</p>)}</details>}
        </section>
        {t.built.length > 0 && (
          <section className="card">
            <h2>What built it?</h2>
            {t.built.map((b) => (
              <div key={b.name}>
                <h3>{b.name}</h3>
                <dl>{b.answers.map((a) => <div key={a.question}><dt>{a.question}</dt><dd><b>{a.answer}</b>{a.why && `: ${a.why}`}</dd></div>)}</dl>
                {b.maybe && <p className="muted small">{upper(b.maybe)}</p>}
              </div>
            ))}
          </section>
        )}
      </div>
    </>
  )
}
