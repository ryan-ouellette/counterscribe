import { useRead, type MapAnswer } from './api'
import { toMap } from './go'
import { LOOKS } from './generated/core'
import { Failed, Icon, Title, Working, Yours } from './parts'
import { Picture } from './Picture'

const UNREAD = "Couldn't check"

export function Map({ id }: { id: string }) {
  const { answer, before, problem, readAgain } = useRead<MapAnswer>('/api/lineage/map', id)
  const choices = (answer ?? before)?.choices ?? []
  const groups = [...new Set(choices.map((c) => c.group))]
  return (
    <>
      <Title page="Map" readAt={answer?.read_at} readAgain={readAgain}>Map</Title>
      <p className="muted">Read left to right: where data comes from, the tables, and what uses them. A table's box opens its page.</p>
      <Working on={!answer && !problem} />
      {choices.length > 0 && !problem && (
        <form className="filters" onSubmit={(e) => e.preventDefault()}>
          <label>
            Show
            <select value={id || answer?.id || choices[0]!.id} onChange={(e) => { window.location.hash = toMap(e.target.value) }}>
              {groups.map((g) => <optgroup key={g} label={g}>{choices.filter((c) => c.group === g).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</optgroup>)}
            </select>
          </label>
        </form>
      )}
      {problem && <Failed title={problem.gone ? "This map isn't here" : "Lineage couldn't be worked out"} problem={problem} again={readAgain} />}
      {problem?.gone && <p><a href={toMap()}>Show the first model</a></p>}
      <Yours of={answer} />
      {answer && !answer.choices.length && !answer.no_models && <p className="card">No models are set up for lineage. Add one under <code>model_source.folders</code>.</p>}
      {answer?.unread && <Unread name={answer.name} why={answer.unread} />}
      {answer?.picture && (answer.picture.empty
        ? <p className="card">{answer.name}: Nothing feeds or uses this.</p>
        : <Picture key={answer.id} picture={answer.picture} title={answer.picture.scene.title} />)}
    </>
  )
}

/** A model or table that couldn't be read: a box with "?" and its reason, never an empty space. */
export function Unread({ name, why }: { name: string; why: string }) {
  return (
    <div className="card unread">
      <h2><Icon path={LOOKS[UNREAD]!.icon} /> {name}</h2>
      <p>{UNREAD}: {why}</p>
    </div>
  )
}
