import { useCallback, useEffect, useRef, useState } from 'react'
import { ask, asProblem, send, type AiAnswer, type AiJob, type AiStarted, type AiState, type AiWhat, type AskFor, type DescriptionItem, type DraftChanged } from './api'
import { RISK_ICON } from './generated/core'
import { toDescription } from './go'
import { Icon, plural, upper } from './parts'

// Asking AI for drafts, and for another wording of one. The service says every sentence about how that goes: this page asks it once a second, only while AI works

const AI = '/api/descriptions/ai'
export const NEVER_DATA = 'What is sent: names, types, formulas and public texts about them. Never data.'

export interface Ai { state?: AiState; said: string; busy: boolean; start: (path: '/ask' | '/change' | '/stop', body: object) => Promise<boolean>; earlier: () => Promise<void>; look: () => Promise<void> }

/** on: whether AI can be asked from this page at all. more: called when drafts were saved, or it ended. */
export function useAi(on: boolean, more: () => void): Ai {
  const [state, setState] = useState<AiState>()
  const [said, setSaid] = useState('')
  const [busy, setBusy] = useState(false)
  const last = useRef<AiState>(undefined)
  const here = useRef(true)
  const tell = useRef(more)
  tell.current = more
  useEffect(() => { here.current = true; return () => { here.current = false } }, [])
  const put = useCallback((now: AiState) => {
    if (!here.current) return
    const before = last.current?.job
    last.current = now
    setState(now)
    if (before && now.job && (now.job.saved > before.saved || (before.working && !now.job.working))) tell.current()
  }, [])
  const look = useCallback(() => ask<AiState>(AI).then((now) => { if (here.current) setSaid(''); put(now) }, (e) => { if (here.current) setSaid(upper(asProblem(e).message)) }), [put])
  useEffect(() => { if (on) void look() }, [on, look])
  const going = on && (state?.job?.working || !!state?.busy)
  const [beat, setBeat] = useState(0)
  useEffect(() => {
    if (!going) return
    const wait = setTimeout(() => void look().then(() => { if (here.current) setBeat((n) => n + 1) }), 1000)
    return () => clearTimeout(wait)
  }, [going, beat, look])
  const once = async (does: () => Promise<void>) => {
    if (busy) return
    setBusy(true)
    setSaid('')
    try { await does() } catch (e) { if (here.current) setSaid(upper(asProblem(e).message)) }
    if (here.current) setBusy(false)
  }
  return {
    state, said, busy, look,
    start: async (path, body) => {
      let asked = false
      await once(async () => {
        const found = await send<AiStarted | AiState>(`${AI}${path}`, body)
        if (!('result' in found)) put(found)
        else if (found.result === 'asked') { asked = true; put(found.state) }
        else if (here.current) setSaid(found.words)
      })
      return asked
    },
    earlier: () => once(async () => { await send(`${AI}/earlier`, {}); await look(); tell.current() }),
  }
}

/** How far it is, in the service's own words, and the one thing that can be done meanwhile. */
export function Progress({ ai, job }: { ai: Ai; job: AiJob }) {
  const many = job.kind === 'draft'
  return (
    <>
      {job.words && <p role="status" className={job.working ? 'told' : 'told ended'}><b>{job.words}</b></p>}
      {job.working && (
        <p className="buttons">
          {job.stopping ? <span className="small">Stopping after this request…</span>
            : <button type="button" aria-disabled={ai.busy} onClick={() => void ai.start('/stop', {})}>{many ? 'Stop after this table' : 'Stop'}</button>}
          {many && !job.stopping && <span className="small">{job.saved ? `${plural(job.saved, 'draft')} saved so far. ` : ''}You can go on reviewing. Each draft is saved as soon as it is there.</span>}
        </p>
      )}
      {job.not_drafted.length > 0 && (
        <>
          <h3>Not drafted</h3>
          <ul>{job.not_drafted.map((x) => <li key={x.id}><a href={toDescription(x.id)}>{x.name}</a>: {x.why}</li>)}</ul>
        </>
      )}
    </>
  )
}

/** Only when AI can't be used: then nobody takes them for an answer of today. */
export function Earlier({ ai }: { ai: Ai }) {
  const n = ai.state?.earlier ?? 0
  if (!n) return null
  return (
    <p className="buttons">
      <button type="button" aria-disabled={ai.busy} aria-describedby="earlier" onClick={() => void ai.earlier()}>Show drafts made earlier</button>
      <span id="earlier" className="small">{plural(n, 'draft')} that AI made before today. Each one says so. AI isn't asked now.</span>
    </p>
  )
}

/** Above the list: which ones, exactly what would be sent, and how it goes. */
export function AskForDrafts({ of, more }: { of: AskFor; more: () => void }) {
  const ai = useAi(!of.off, more)
  const [out, setOut] = useState<string[]>([])
  const [what, setWhat] = useState<AiWhat>()
  const [asking, setAsking] = useState(false)
  const picked = of.items.filter((i) => !out.includes(i.id)).map((i) => i.id)
  const which = picked.join()
  useEffect(() => setWhat(undefined), [which])
  if (of.off) return of.items.length ? <p className="card">You can't ask AI here. {upper(of.off)}</p> : null
  const { state } = ai
  const job = state?.job?.kind === 'draft' ? state.job : undefined
  if (!state) return ai.said ? <p className="card failed" role="alert">{ai.said}</p> : null
  if (!of.items.length && !job && !ai.said) return null
  const see = async () => {
    if (asking) return
    setAsking(true)
    try { setWhat(await send<AiWhat>(`${AI}/what`, { items: picked })) } catch (e) { setWhat({ problem_words: upper(asProblem(e).message), requests: [], held_back: [] }) }
    setAsking(false)
  }
  const left = job && !job.working ? job.left.filter((id) => of.items.some((i) => i.id === id)) : []
  const free = !job?.working && !state.busy && !state.cant && !state.job?.working
  return (
    <section className="card" aria-labelledby="ask-ai">
      <h2 id="ask-ai">Ask AI for drafts</h2>
      {ai.said && <p role="alert" className="notice">{ai.said}</p>}
      {state.cant && !job && <p role="status" className="told"><b>{state.cant}</b></p>}
      {state.busy && <p role="status" className="told">{state.busy}</p>}
      {state.job?.working && state.job.kind === 'change' && <p role="status" className="told">{state.job.words}</p>}
      {job && <Progress ai={ai} job={job} />}
      {free && left.length > 0 && <p className="buttons"><button type="button" className="main" aria-disabled={ai.busy} onClick={() => void ai.start('/ask', { items: left })}>{job!.saved ? 'Ask for the rest' : 'Ask again'}</button><span className="small">{plural(left.length, 'item')} left. {NEVER_DATA}</span></p>}
      {free && !left.length && of.items.length > 0 && (
        <>
          <p className="buttons">
            <button type="button" className="main" aria-disabled={ai.busy || !picked.length} aria-describedby="sent" onClick={() => picked.length && void ai.start('/ask', { items: picked })}>{ai.busy ? 'Asking…' : picked.length ? `Ask AI for ${plural(picked.length, 'draft')}` : 'Ask AI for drafts'}</button>
            <span id="sent" className="small">{picked.length ? `${state.name}. ${NEVER_DATA} AI only drafts: a person signs.` : 'Pick at least one below.'}</span>
          </p>
          <details>
            <summary>Pick which ones ({picked.length} of {of.items.length})</summary>
            <ul className="picks">{of.items.map((i) => (
              <li key={i.id}><label className="tick"><input type="checkbox" checked={!out.includes(i.id)} onChange={() => setOut(out.includes(i.id) ? out.filter((x) => x !== i.id) : [...out, i.id])} /><span>{i.name} <span className="muted">{i.kind}{i.table && ` in ${i.table}`}</span></span></label></li>
            ))}</ul>
          </details>
          {picked.length > 0 && !what && <p><button type="button" className="quiet" onClick={() => void see()}>{asking ? 'Working it out…' : 'See exactly what is sent'}</button></p>}
          {what && <What of={what} name={state.name} />}
        </>
      )}
      <Earlier ai={ai} />
    </section>
  )
}

function What({ of, name }: { of: AiWhat; name: string }) {
  if (of.problem_words) return <p role="status" className="notice">{of.problem_words}</p>
  return (
    <div role="status">
      <p>This is every word that would go to {name}. Nothing has been sent.</p>
      {of.requests.map((r, n) => <details key={n}><summary>{r.table}: {plural(r.items, 'item')}</summary><pre className="sent" tabIndex={0} aria-label={`What is sent about ${r.table}`}>{r.text}</pre></details>)}
      <p className="small">{of.held_back.length ? `Held back: ${of.held_back.map((h) => `${plural(h.count, 'piece')} (${h.why})`).join(', ')}.` : 'Nothing is held back.'}</p>
    </div>
  )
}

/** The draft as it is and the one AI gave, side by side. Nothing of the new one is kept until they say so. */
export function Compare({ answer: a, name, kept, put }: { answer: AiAnswer; name: string; kept: (words: string) => void; put: (i: DescriptionItem) => void }) {
  const [said, setSaid] = useState('')
  const [busy, setBusy] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [a.token])
  const pick = async (isNew: boolean) => {
    if (busy) return
    setBusy(true)
    setSaid('')
    try {
      const found = await send<DraftChanged>(`${AI}/keep`, { token: a.token, new: isNew })
      if ('item' in found) { put(found.item); kept(found.result === 'changed' ? upper(found.words) : isNew ? 'The new wording is kept. Nothing is signed yet.' : 'The wording stays as it was.') }
      else setSaid(upper(found.words))
    } catch (e) { setSaid(upper(asProblem(e).message)) }
    setBusy(false)
  }
  return (
    <div className="fields">
      <h3 ref={heading} tabIndex={-1}>Which wording do you keep?</h3>
      {said && <p role="alert" className="notice">{said}</p>}
      <div className="texts">
        <section className="wording"><h4>As it is now</h4><p className="text">{a.was}</p></section>
        <section className="wording new"><h4>New, from {name}</h4><p className="text">{a.text}</p></section>
      </div>
      {a.from_person.length > 0 && <p className="guess"><Icon path={RISK_ICON} /><span><b>From you, not from a source:</b> {a.from_person.join(', ')}. Check that it is true.</span></p>}
      {a.from_nobody.length > 0 && <p className="guess"><Icon path={RISK_ICON} /><span><b>New words that no source has:</b> {a.from_nobody.join(', ')}. Check that they don't change the meaning.</span></p>}
      {a.problems.length > 0 && <div className="notice"><p>The new wording can't be kept:</p><ul>{a.problems.map((p) => <li key={p}>{upper(p)}</li>)}</ul></div>}
      {a.warnings.length > 0 && <ul>{a.warnings.map((w) => <li key={w}>{upper(w)}</li>)}</ul>}
      <p className="buttons">
        {a.problems.length === 0 && <button type="button" className="main" aria-disabled={busy} onClick={() => void pick(true)}>{busy ? 'Saving…' : 'Keep the new wording'}</button>}
        <button type="button" className="other" aria-disabled={busy} onClick={() => void pick(false)}>Keep it as it is</button>
        <span className="small">Nothing changes until you pick one. You can pick for 10 minutes.</span>
      </p>
      <details><summary>What was sent to {name}</summary><pre className="sent" tabIndex={0} aria-label="What was sent">{a.sent}</pre></details>
    </div>
  )
}
