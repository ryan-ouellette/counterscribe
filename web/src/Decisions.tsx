import { useId } from 'react'
import { useRead, type DecisionsAnswer } from './api'
import { COVERAGE } from './go'
import { DecisionCard, Failed, Title, Working } from './parts'

export function Decisions() {
  const { answer, problem, readAgain } = useRead<DecisionsAnswer>('/api/lineage/decisions')
  const nobody = useId()
  return (
    <>
      <Title page="Decisions" readAt={answer?.read_at} readAgain={readAgain}>Decisions</Title>
      <p className="muted">What owners signed about a gap. The ones that need a look come first. Signers' names are never shown.</p>
      <Working on={!answer && !problem} />
      {problem && <Failed title="Lineage couldn't be worked out" problem={problem} again={readAgain} />}
      {answer?.nobody && <p id={nobody} className="card">Nobody can sign: {answer.nobody}</p>}
      {answer?.problem && <p className="card failed">Couldn't check the decisions: {answer.problem}.</p>}
      {answer && !answer.problem && !answer.groups.length && <p className="card">No decisions yet. Open a table that needs attention on <a href={COVERAGE}>Coverage</a>.</p>}
      {answer?.groups.map((g) => (
        <section key={g.name} className="card">
          <h2>{g.name} ({g.items.length})</h2>
          {g.means && <p className="muted small">{g.means}</p>}
          {g.items.map((d) => <DecisionCard key={d.id} d={d} nobody={nobody} />)}
        </section>
      ))}
    </>
  )
}
