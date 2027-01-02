import { useEffect, useId, useRef, useState } from 'react'
import { asProblem, ask, isStopped, useNewest, type Place, type Places, type TablePage } from './api'
import type { Deciding } from './deciding'
import { Blocked, plural, upper } from './parts'
import { Above, AfterForm, fieldOf, Roles, Step, Told, Wrong } from './Steps'
import { day, momentInZone } from './times'

// Making a decision about a table: the buttons, and the form of each kind. The steps after a form are in Steps.tsx.

const MOST_SOURCES = 10

export function Decide({ t, on, nobody }: { t: TablePage; on: Deciding; nobody: string }) {
  const { action, step } = on
  const buttons = useRef<Record<string, HTMLButtonElement | null>>({})
  const ready = t.actions.filter((a) => a.ready)
  return (
    <>
      {on.failed && <Told calm={on.calm}>{on.failed}</Told>}
      {(!action || step.is === 'form') && ready.length > 0 && (
        <p className="buttons">
          {ready.map((a) => (
            <button key={a.kind} ref={(b) => { buttons.current[a.kind] = b }} type="button" aria-expanded={a === action} onClick={() => on.open(a.kind)}>{a.name}</button>
          ))}
        </p>
      )}
      {!action && <Blocked actions={t.actions.filter((a) => !a.ready).map((a) => ({ name: a.name, why: a.why_not }))} nobody={nobody} />}
      {action && step.is === 'form' && <Form key={action.kind} t={t} on={on} step={step} cancel={() => { on.close(); buttons.current[action.kind]?.focus() }} />}
      {action && <AfterForm on={on} />}
    </>
  )
}

const LABELS: Record<string, Record<string, string>> = {
  lineage_link: { sources: 'Filled from', words: 'Note' },
  lineage_load: { words: "How it's loaded", source_kind: 'Kind of source', team: 'Team' },
  lineage_exception: { words: 'Reason', until: 'Accept until' },
}
const LENGTH = '10 to 300 characters. Name a team or a role, never a person.'
const HINTS: Record<string, string> = {
  lineage_link: `How do you know? ${LENGTH}`,
  lineage_load: `What fills it, and how often? ${LENGTH}`,
  lineage_exception: `Why is this acceptable for now? ${LENGTH}`,
}

function Form({ t, on, step, cancel }: { t: TablePage; on: Deciding; step: Extract<Deciding['step'], { is: 'form' }>; cancel: () => void }) {
  const id = useId()
  const { draft, write, busy, old } = on
  const { problems, said, calm } = step
  const action = on.action!
  const labels: Record<string, string> = { ...LABELS[action.kind], role: 'Sign as' }

  const { field, beside } = fieldOf(id, problems)
  const place = action.places.find((p) => p.id === draft.place)

  return (
    <Step on={on} title={on.title}>
      <Above said={said} calm={calm} />
      {old && <p>These are the answers signed on {momentInZone(old.signed_at)}.{old.remarks.map((r) => ` ${upper(r)}.`)}</p>}
      <Wrong on={on} id={id} problems={problems} labels={labels} old={step.old} />
      <form className="fields" noValidate onSubmit={(e) => { e.preventDefault(); on.check() }}>
        {action.places.length > 1 ? (
          <div>
            <label htmlFor={`${id}place`}>About</label>
            <select id={`${id}place`} value={draft.place} onChange={(e) => write({ place: e.target.value, sources: [] })}>
              {action.places.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </div>
        ) : <p>About: <b>{place?.name}</b></p>}

        {labels.sources && (
          <fieldset>
            <legend>{labels.sources}</legend>
            {beside('sources')}
            <Sources key={draft.place} table={t.id} place={draft.place} picked={draft.sources} pick={(sources) => write({ sources })} field={field('sources')} />
          </fieldset>
        )}

        <div>
          <label htmlFor={`${id}words`}>{labels.words}</label>
          <p id={`${id}words-hint`} className="muted small">{HINTS[action.kind]}</p>
          {beside('words')}
          <textarea {...field('words')} rows={3} maxLength={1000} value={draft.words} onChange={(e) => write({ words: e.target.value })} />
        </div>

        {labels.source_kind && (
          <div>
            <label htmlFor={`${id}source_kind`}>{labels.source_kind}</label>
            <p id={`${id}source_kind-hint`} className="muted small">Pick one, or type your own.</p>
            {beside('source_kind')}
            <input {...field('source_kind')} list={`${id}kinds`} maxLength={200} autoComplete="off" value={draft.source_kind} onChange={(e) => write({ source_kind: e.target.value })} />
            <datalist id={`${id}kinds`}>{t.form!.source_kinds.map((k) => <option key={k} value={k} />)}</datalist>
          </div>
        )}
        {labels.team && (
          <div>
            <label htmlFor={`${id}team`}>{labels.team}</label>
            <p id={`${id}team-hint`} className="muted small">The team that looks after the load.</p>
            {beside('team')}
            <select {...field('team')} value={draft.team} onChange={(e) => write({ team: e.target.value })}>
              <option value="">Choose a team</option>
              {t.form!.teams.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
          </div>
        )}
        {labels.until && (
          <div>
            <label htmlFor={`${id}until`}>{labels.until}</label>
            <p id={`${id}until-hint`} className="muted small">From {day(t.form!.first_day)} to {day(t.form!.last_day)}. It ends at the end of that day, by this computer's date.</p>
            {beside('until')}
            <input {...field('until')} type="date" min={t.form!.first_day} max={t.form!.last_day} value={draft.until} onChange={(e) => write({ until: e.target.value })} />
          </div>
        )}
        <Roles id={id} roles={action.roles} picked={draft.role} pick={(role) => write({ role })} problems={problems} label={labels.role!} />
        <p className="buttons">
          <button type="submit" className="main" aria-disabled={busy}>{busy ? 'Checking…' : 'Continue'}</button>
          <button type="button" className="other" onClick={() => busy || cancel()}>Cancel</button>
          <span className="muted small">Nothing is signed yet. The next step shows what would change.</span>
        </p>
      </form>
    </Step>
  )
}

interface Picking { table: string; place: string; picked: Place[]; pick: (p: Place[]) => void; field: { id: string } }

function Sources({ table, place, picked, pick, field }: Picking) {
  const [text, setText] = useState('')
  const [found, setFound] = useState<Places>()
  const [problem, setProblem] = useState('')
  const newest = useNewest()
  const find = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const wait = setTimeout(() => ask<Places>(`/api/lineage/tables/${encodeURIComponent(table)}/sources`, { place, text }, newest()).then(
      (list) => { setProblem(''); setFound(list) },
      (e) => { if (!isStopped(e)) { setFound(undefined); setProblem(asProblem(e).message) } }), text ? 200 : 0)
    return () => clearTimeout(wait)
  }, [table, place, text, newest])
  const full = picked.length >= MOST_SOURCES
  const has = (s: Place) => picked.some((p) => p.id === s.id)
  return (
    <>
      <p id={`${field.id}-hint`} className="muted small">Pick 1 to {MOST_SOURCES} tables of the same warehouse.</p>
      {picked.length > 0 && (
        <ul className="picked" aria-label="Picked">
          {picked.map((p) => (
            <li key={p.id}>{p.name} <button type="button" className="quiet" onClick={() => { pick(picked.filter((x) => x.id !== p.id)); find.current?.focus() }}>Remove<span className="unseen"> {p.name}</span></button></li>
          ))}
        </ul>
      )}
      <label htmlFor={field.id}>Find a table</label>
      <input {...field} ref={find} type="search" maxLength={200} autoComplete="off" value={text} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') e.preventDefault() }} />
      <p role="status" className="muted small">
        {problem ? upper(problem) : !found ? 'Listing the tables…' : !found.total ? 'No table matches.'
          : found.total > found.items.length ? `The first ${found.items.length} of ${plural(found.total, 'table')}. Type to find others.` : plural(found.total, 'table')}
        {full && ` ${MOST_SOURCES} are picked, which is the most.`}
      </p>
      {found && found.items.length > 0 && (
        <ul className="choices">
          {found.items.map((s) => (
            <li key={s.id}>
              <label><input type="checkbox" checked={has(s)} disabled={full && !has(s)} onChange={(e) => pick(e.target.checked ? [...picked, s] : picked.filter((p) => p.id !== s.id))} /> {s.name}</label>
            </li>
          ))}
        </ul>
      )}
      {found?.note && <p className="muted small">{upper(found.note)}</p>}
    </>
  )
}
