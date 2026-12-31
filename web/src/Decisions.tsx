import { useEffect, useId, useState } from 'react'
import { useRead, type DecisionsAnswer } from './api'
import { cardOf, NOTHING_WRITTEN, useDeciding, type Forms } from './deciding'
import { DecisionCard } from './DecisionCard'
import { COVERAGE, signAgain, takeProving } from './go'
import { Failed, Nobody, Title, Working, Yours } from './parts'
import { Result, Told } from './Steps'

export function Decisions() {
  const { answer, problem, readAgain } = useRead<DecisionsAnswer>('/api/lineage/decisions')
  const [forms, setForms] = useState<Forms>(NOTHING_WRITTEN) // kept here, so reading again never loses what someone wrote
  const [gone, setGone] = useState('')
  return (
    <>
      <Title page="Decisions" readAt={answer?.read_at} readAgain={() => { setGone(''); readAgain() }}>Decisions</Title>
      <p className="muted">What owners signed about a gap. The ones that need a look come first. Signers' names are never shown.</p>
      {gone && <Result title="Withdrawn.">{gone}</Result>}
      <Working on={!answer && !problem} />
      {problem && <Failed title="Lineage couldn't be worked out" problem={problem} again={readAgain} />}
      <Yours of={answer} />
      {answer && !answer.no_models && <Groups answer={answer} forms={forms} setForms={setForms} started={() => setGone('')} done={(what) => { setForms(NOTHING_WRITTEN); setGone(what); readAgain() }} />}
    </>
  )
}

interface Showing { answer: DecisionsAnswer; forms: Forms; setForms: (f: Forms) => void; started: () => void; done: (what: string) => void }

function Groups({ answer, forms, setForms, started, done }: Showing) {
  const nobody = useId()
  const on = useDeciding({
    forms, setForms, started, cards: answer.groups.flatMap((g) => g.items.map((d) => cardOf(g.name, d.id))),
    done: (_, decision) => {
      const d = answer.groups.flatMap((g) => g.items).find((x) => x.id === decision)
      done(d ? `The ${d.kind.toLowerCase()} for ${d.about} counts for nothing now.` : 'It counts for nothing now.')
    },
  })
  useEffect(() => {
    const which = takeProving()
    if (which) void on.comeBack(which)
  }, []) // once, when the page opens
  return (
    <>
      {on.failed && <Told calm={on.calm}>{on.failed}</Told>}
      {answer.nobody && <Nobody id={nobody} why={answer.nobody} className="card" />}
      {answer.problem && <p className="card failed">Couldn't check the decisions: {answer.problem}.</p>}
      {!answer.problem && !answer.groups.length && <p className="card">No decisions yet. Open a table that needs attention on <a href={COVERAGE}>Coverage</a>.</p>}
      {answer.groups.map((g) => (
        <section key={g.name} className="card">
          <h2>{g.name} ({g.items.length})</h2>
          {g.means && <p className="muted small">{g.means}</p>}
          {g.items.map((d) => <DecisionCard key={d.id} d={d} on={on} group={g.name} nobody={nobody} again={() => signAgain(d.tables[0]!.id, d.id)} />)}
        </section>
      ))}
    </>
  )
}
