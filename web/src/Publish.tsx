import { useCallback, useEffect, useRef, useState } from 'react'
import { ask, asProblem, isStopped, send, useNewest, type Problem, type Published, type PublishLook, type Publishable } from './api'
import { DESCRIPTIONS, toDescription } from './go'
import { Failed, plural, Title, Working, upper } from './parts'
import { Result } from './Steps'
import { moment } from './times'

const PUBLISH = '/api/descriptions/publish', UNDO = '/api/descriptions/publish/undo'
/** What came of a press. Nothing is ever sent a second time by itself. */
type Came = { is: 'published' | 'put back'; of: Published } | { is: 'refused'; words: string; details: string; more?: string; gone?: string[]; marks?: Record<string, string> } | { is: 'unknown'; token: string; back: boolean; words: string }

/** What is different in the list, after a refusal: the new one is compared with the one that was read. */
function compared(before: Publishable[], now: Publishable[]): { marks: Record<string, string>; gone: string[] } {
  const was = new Map(before.map((i) => [i.id, i]))
  const marks = Object.fromEntries(now.flatMap((i) => {
    const old = was.get(i.id)
    return !old ? [[i.id, 'New on the list']] : old.now !== i.now || old.after !== i.after ? [[i.id, 'Changed since you looked']] : []
  }))
  return { marks, gone: before.filter((i) => !now.some((x) => x.id === i.id)).map((i) => i.name) }
}

/** Signed descriptions, from the ledger into the model file: every change first, then one press for exactly that list, and a way back. */
export function Publish() {
  const [page, setPage] = useState<PublishLook>()
  const [back, setBack] = useState<PublishLook>()         // what undoing would put back, while somebody is asked once more
  const [problem, setProblem] = useState<Problem>()
  const [came, setCame] = useState<Came>()
  const [busy, setBusy] = useState(false)
  const [again, setAgain] = useState(false)               // with the ones that were published before and taken out since
  const sending = useRef(false)
  const here = useRef(true)
  useEffect(() => { here.current = true; return () => { here.current = false } }, [])

  const newest = useNewest()
  const look = useCallback((again: boolean) => {
    setAgain(again)
    return ask<PublishLook>(PUBLISH, again ? { again: 'true' } : {}, newest()).then(
      (found) => { setProblem(undefined); setPage(found); return found },
      (e) => { if (!isStopped(e)) { setPage(undefined); setProblem(asProblem(e)) } return undefined })
  }, [newest])
  useEffect(() => { void look(false) }, [look])

  const once = async (what: () => Promise<void>) => {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    await what()
    sending.current = false
    if (here.current) setBusy(false)
  }
  const lookAgain = () => once(async () => { setCame(undefined); setBack(undefined); await look(again) })
  const ended = async (to: Came) => { if (here.current) { setCame(to); setBack(undefined); await look(false) } }
  /** Nothing came of it. The list is read again first, and nothing can be pressed until that is done: the button below is never for a list that nobody read. */
  const refused = async (words: string, details: string, undoing: boolean) => {
    const before = page?.items ?? []
    const now = await look(again)
    if (!here.current) return
    setBack(undefined)
    if (undoing) return setCame({ is: 'refused', words, details, more: now?.last && !now.last.why_not && !now.stop ? 'Press Undo in the model to see what goes back as it is now.' : '' })
    setCame({ is: 'refused', words, details, ...(now?.token ? { more: 'This is the list as it is now. Read it, then publish.', ...compared(before, now.items) } : {}) })
  }
  const press = (token: string, undoing: boolean) => once(async () => {
    setCame(undefined)
    let found: Published
    try {
      found = await send<Published>(undoing ? UNDO : PUBLISH, { token })
    } catch (e) {
      return await ended({ is: 'unknown', token, back: undoing, words: asProblem(e).message })
    }
    if ('holds' in found) await ended({ is: undoing ? 'put back' : 'published', of: found })
    else await refused(found.words, found.details ?? '', undoing)
  })
  const find = (c: Extract<Came, { is: 'unknown' }>) => once(async () => {
    let words: string
    try {
      const { result } = await send<{ result: string }>(`${PUBLISH}/look`, { token: c.token })
      if (result === 'done') return await ended({ is: c.back ? 'put back' : 'published', of: { result: 'done', count: 0, of: 0, holds: true } })
      if (result === 'not done') return await refused('Nothing was written. The model is as it was.', '', c.back)
      words = 'The model file holds something else than either before or after. Look at the list below: it shows what the model says now.'
    } catch (e) { words = asProblem(e).message }
    if (here.current) setCame({ ...c, words })
  })
  const askBack = () => once(async () => {
    setCame(undefined)
    try {
      const found = await ask<PublishLook>(UNDO)
      if (!here.current) return
      if (found.stop) await ended({ is: 'refused', words: found.stop, details: found.details })
      else setBack(found)
    } catch (e) { if (here.current) setCame({ is: 'refused', words: upper(asProblem(e).message), details: '' }) }
  })

  const n = page?.items.length ?? 0
  return (
    <>
      <div className="way"><a href={DESCRIPTIONS}>Back to the descriptions</a><button type="button" aria-disabled={busy} onClick={lookAgain}>{busy ? 'Working…' : page?.stop ? 'Check again' : 'Look again'}</button></div>
      <Title page="Publish">Publish</Title>
      <p className="muted">{page?.model && `${page.model}. `}Write what is signed into the Power BI model file.</p>
      <Working on={!page && !problem} what="Comparing what is signed with the model…" />
      {problem && <Failed title="This couldn't be worked out" problem={problem} again={() => void look(again)} />}
      {came && <CameOfIt key={came.is + ('words' in came ? came.words : '')} came={came} busy={busy} find={find} />}
      {back ? <Back look={back} busy={busy} press={() => press(back.token, true)} cancel={() => setBack(undefined)} /> : page && (
        <>
          {page.cant && <p className="card">{n ? 'You can read this, but not publish it. ' : ''}{page.cant}</p>}
          {page.stop && !(came?.is === 'refused' && came.words === page.stop) && <div className="card failed" role="alert"><h2>Nothing can be written now</h2><p>{page.stop}</p><Details of={page.details} /></div>}
          {!n && !page.cant && !page.stop && (
            <section className="card">
              <h2>Nothing is waiting to be published</h2>
              <p>{page.taken_out ? 'What was taken out of the model is below.' : 'Everything that is signed is in the model.'} <a href={DESCRIPTIONS}>See the descriptions</a></p>
            </section>
          )}
          {n > 0 && (
            <section className="card">
              <h2>{page.token ? `${plural(n, 'description')} will change in the model` : `${plural(n, 'description')} signed, and not in the model yet`}</h2>
              <List items={page.items} after={page.token ? 'After publishing' : 'Signed'} marks={came?.is === 'refused' ? came.marks : undefined} />
              {page.token && (
                <>
                  <p>Only these descriptions change. No formula, name or data. The ledger doesn't change either.</p>
                  <p className="buttons">
                    <button type="button" className="main" aria-disabled={busy} aria-describedby="once" onClick={() => press(page.token, false)}>{busy ? 'Working…' : `Publish ${plural(n, 'description')}`}</button>
                    <span id="once" className="small">This writes exactly this list, once. It can be used for {page.minutes} minutes, and it can be undone.</span>
                  </p>
                </>
              )}
            </section>
          )}
          {page.taken_out > 0 && (
            <section className="card">
              <h2>Published before, and taken out since</h2>
              <p>{plural(page.taken_out, 'signed description')} {page.taken_out === 1 ? 'was' : 'were'} in the model before. {page.taken_out === 1 ? "It doesn't" : "They don't"} go in again by {page.taken_out === 1 ? 'itself' : 'themselves'}.</p>
              <p className="buttons"><button type="button" aria-disabled={busy} onClick={() => once(async () => { setCame(undefined); await look(true) })}>{`Put ${page.taken_out === 1 ? 'it' : 'them'} on the list again`}</button></p>
            </section>
          )}
          {page.left_out.length > 0 && (
            <section className="card">
              <h2>Left out</h2>
              <ul>{page.left_out.map((x) => <li key={x.id + x.why}>{x.id ? <a href={toDescription(x.id)}>{x.name}</a> : x.name}: {x.why}</li>)}</ul>
            </section>
          )}
          {page.last && (
            <section className="card">
              <h2>Last published</h2>
              {page.last.at && <p>{plural(page.last.count, 'description')}, on {moment(page.last.at)}.</p>}
              {page.last.why_not ? <p>{page.last.why_not}</p>
                : <p className="buttons"><button type="button" aria-disabled={busy} onClick={askBack}>Undo in the model…</button><span className="small">You see first what goes back. No signature changes.</span></p>}
            </section>
          )}
        </>
      )}
    </>
  )
}

function CameOfIt({ came, busy, find }: { came: Came; busy: boolean; find: (c: Extract<Came, { is: 'unknown' }>) => void }) {
  if (came.is === 'refused') {
    const { gone = [], marks } = came
    return (
      <Result title={came.words} not>
        {came.more}
        {marks && Object.keys(marks).length > 0 && ' What changed is marked.'}{marks && !gone.length && !Object.keys(marks).length && ' No description on the list changed.'}
        {gone.length > 0 && ` No longer on the list: ${gone.join(', ')}.`}
        <Details of={came.details} />
      </Result>
    )
  }
  if (came.is === 'unknown') return (
    <Result title="We don't know if this was written." not>
      <p>{came.words} Nothing is sent a second time.</p>
      <p className="buttons"><button type="button" aria-disabled={busy} onClick={() => find(came)}>{busy ? 'Looking…' : 'Look in the model'}</button></p>
    </Result>
  )
  const { count, of, holds, result } = came.of as Extract<Published, { count: number }>
  const many = count ? plural(count, 'description') : 'The descriptions'
  if (result === 'in part') return <Result title={`Only ${count} of ${of} were written.`} not>The model file couldn't be written to after that. What is done stays done. Look at what is left below, or undo it.</Result>
  if (came.is === 'put back') return <Result title={`${many} put back.`}>{holds ? 'The model file is exactly as it was before. ' : "The model file couldn't be read back. Press Look again. "}No signature changed.</Result>
  return <Result title={`${many} published.`}>{holds ? 'Read back: the model file holds each signed text, word for word.' : "The model file couldn't be read back as it was written. Press Look again."}</Result>
}

const Details = ({ of }: { of: string }) => (of ? <details><summary>Technical details</summary><p className="problem small">{of}</p></details> : null)

/** Asked once more before anything goes back. */
function Back({ look, busy, press, cancel }: { look: PublishLook; busy: boolean; press: () => void; cancel: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  return (
    <section className="card">
      <h2 ref={heading} tabIndex={-1}>You are about to take {plural(look.items.length, 'description')} out again</h2>
      <p>The model file goes back to exactly what it was before. The signatures stay, so these can be published again.</p>
      <List items={look.items} after="Goes back to" />
      <p className="buttons">
        <button type="button" className="main" aria-disabled={busy} onClick={press}>{busy ? 'Working…' : 'Undo in the model'}</button>
        <button type="button" className="other" onClick={() => busy || cancel()}>Cancel</button>
      </p>
    </section>
  )
}

function List({ items, after, marks = {} }: { items: Publishable[]; after: string; marks?: Record<string, string> }) {
  const several = new Set(items.map((i) => i.model)).size > 1
  return (
    <ol className="signing">
      {items.map((t) => (
        <li key={t.id} className={marks[t.id] && 'changed'}>
          {marks[t.id] && <p className="small"><b>{marks[t.id]}</b></p>}
          <p className="head"><b>{t.name}</b> <span className="muted">{upper(t.kind)}{t.table && ` in ${t.table}`}{several && `, ${t.model}`}</span> <a href={toDescription(t.id)}>Open<span className="unseen"> {t.name}</span></a></p>
          <dl className="change">
            <div><dt>In the model now</dt><dd className={t.now ? 'text' : 'muted'}>{t.now || 'Nothing'}</dd></div>
            <div><dt>{after}</dt><dd className={t.after ? 'text' : 'muted'}>{t.after ? <b>{t.after}</b> : 'Nothing'}</dd></div>
          </dl>
        </li>
      ))}
    </ol>
  )
}
