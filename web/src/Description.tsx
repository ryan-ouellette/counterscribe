import { useEffect, useRef, useState } from 'react'
import { ask, asProblem, isStopped, send, type DescriptionDraft, type DescriptionItem, type DraftChanged, type Problem } from './api'
import { Compare, Earlier, NEVER_DATA, Progress, useAi } from './Asking'
import { Stands } from './Descriptions'
import { LOOKS, RISK_ICON } from './generated/core'
import { DESCRIPTIONS, PUBLISH, takeProving, toDescription } from './go'
import { Blocked, Failed, Icon, Title, upper, Working, Yours } from './parts'
import { AfterPicking, Before, Mark, marked, WhatChanged } from './Signing'
import { useSigningTexts } from './signingTexts'
import { Above, Result, Roles } from './Steps'
import { moment, momentDay, momentInZone } from './times'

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
      {item && <Item item={item} put={setItem} readAgain={() => setTries((n) => n + 1)} />}
    </>
  )
}

function Item({ item, put, readAgain }: { item: DescriptionItem; put: (i: DescriptionItem) => void; readAgain: () => void }) {
  return (
    <>
      <p className="facts">
        <Stands as={item.group}>{item.said}</Stands>
        <span>{upper(item.kind)}{item.table && ` in ${item.table}`}, {item.model}</span>
        {item.facts.map((f) => <span key={f} className="muted">{f}</span>)}
      </p>
      {item.why && <p className="muted">{item.why}.</p>}
      {item.group === 'waiting' && !item.cant.length && <p>The signed text isn't in the model file yet. <a href={PUBLISH}>Go to Publish</a></p>}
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
            <p className="muted small">By the {item.signed.role} on {momentInZone(item.signed.at)}.{item.signed.guess && ' It was a best guess.'}{item.signed.written && ' A person wrote it, without AI.'}</p>
          </section>
        )}
      </div>
      {item.rejected && <section className="card"><h2>The last draft was rejected</h2><p className="muted small">On {moment(item.rejected.when)}</p><p className="text"><b>Reason:</b> {item.rejected.reason}</p></section>}
      {item.drafted && <Draft draft={item.drafted} />}
      {!item.drafted && item.group === 'needs' && !item.rejected && <p className="card">There is no draft for this yet.</p>}
      {!item.cant.length && <Do item={item} put={put} readAgain={readAgain} />}
      {item.cant.length > 0 && <section className="card"><h2>What can be done</h2><Blocked actions={item.cant.map((name) => ({ name, why: [item.off] }))} /></section>}
    </>
  )
}

/** Ask AI or write it, then change the draft, reject it, or sign it. One is open at a time, and what somebody typed stays when it couldn't be saved. */
function Do({ item, put, readAgain }: { item: DescriptionItem; put: (i: DescriptionItem) => void; readAgain: () => void }) {
  const d = item.drafted
  const [open, setOpen] = useState<'' | 'edit' | 'write' | 'wish' | 'reject' | 'sign'>('')
  const [text, setText] = useState('')
  const [wish, setWish] = useState('')
  const [asked, setAsked] = useState(false)               // on this visit: an old request isn't told again
  const [reason, setReason] = useState('')
  const [said, setSaid] = useState('')
  const [done, setDone] = useState('')
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState(false)
  const [role, setRole] = useState('')
  const field = useRef<HTMLTextAreaElement>(null)
  const ai = useAi(item.ask || item.change_by_ai, readAgain)
  const job = ai.state?.job
  const mine = job && (job.which === item.id || job.kind === 'draft') && (asked || job.working) ? job : undefined
  const answer = job?.kind === 'change' && job.which === item.id ? job.answer : null
  const asks = async (path: '/ask' | '/change', body: object) => { if (await ai.start(path, body)) { setAsked(true); setDone('') } }
  const on = useSigningTexts({ together: false, signed: readAgain, fresh: readAgain })
  const [which] = useState(takeProving)
  useEffect(() => { if (which) void on.comeBack(which, (k) => { setOpen('sign'); setSure(k.ticked.length > 0); setRole(k.role) }) }, [which])
  useEffect(() => { if (open && open !== 'sign') field.current?.focus() }, [open])

  const show = (what: typeof open) => { if (busy || on.busy) return; setSaid(''); setDone(''); setOpen(what); on.clear(); if (what === 'edit' && !text) setText(d?.text ?? ''); if (what === 'wish') setAsked(false) }
  const save = async (path: string, body: object, words: string) => {
    if (busy) return
    setBusy(true)
    setSaid('')
    try {
      const found = await send<DraftChanged>(path, { which: item.id, was: item.was, ...body })
      if ('item' in found) put(found.item)
      if (found.result === 'saved' || found.result === 'rejected') { setOpen(''); setText(''); setReason(''); setSure(false); setDone(words) }
      if ('words' in found) setSaid(upper(found.words)) // what was typed stays
    } catch (e) {
      setSaid(`It wasn't saved. ${upper(asProblem(e).message)}`)
    }
    setBusy(false)
  }
  const check = () => void on.check({ items: [{ id: item.id, was: item.was, after: d?.text ?? '' }], ticked: sure ? [item.id] : [], role })
  const { step } = on
  const problems = step.is === 'pick' ? step.problems : []
  const changed = step.is === 'pick' ? step.changed : null
  const other = changed?.items[0]
  useEffect(() => { if (changed) setSure(false) }, [changed]) // they ticked other words
  if (step.is === 'signed') return <Result title="Signed.">It isn't in the model yet. <a href={PUBLISH}>Publish it</a></Result>
  const first = d?.guess && !sure ? 'Tick that you checked this best guess.' : item.roles.length && !role ? 'Choose the role you sign in.' : ''
  return (
    <section className="card">
      <h2>What can be done</h2>
      {done && <p role="status" className="told">{done}</p>}
      {ai.said && <p role="alert" className="notice">{ai.said}</p>}
      {mine && <Progress ai={ai} job={mine} />}
      {ai.state?.cant && !mine && <p role="status" className="told">{ai.state.cant}</p>}
      {ai.state?.busy && <p role="status" className="told">{ai.state.busy}</p>}
      {answer && <Compare answer={answer} name={ai.state!.name} put={put} kept={(words) => { setOpen(''); setWish(''); setAsked(false); setDone(words); void ai.look() }} />}
      {(item.ask || item.write) && !job?.working && (
        <p className="buttons">
          {item.ask && <button type="button" className={open === 'write' ? '' : 'main'} aria-disabled={ai.busy || !!ai.state?.cant || !!ai.state?.busy} aria-describedby="sends" onClick={() => ai.state && !ai.state.cant && !ai.state.busy && void asks('/ask', { items: [item.id] })}>{ai.busy ? 'Asking…' : 'Ask AI'}</button>}
          {item.write && <button type="button" aria-expanded={open === 'write'} onClick={() => show('write')}>Write it myself</button>}
          {item.ask && ai.state && !ai.state.cant && <span id="sends" className="small">{ai.state.name}. {NEVER_DATA}</span>}
        </p>
      )}
      {item.ask && <Earlier ai={ai} />}
      {item.was && !answer && (
        <p className="buttons">
          {!item.sign && <button type="button" aria-expanded={open === 'sign'} onClick={() => show('sign')}>Sign it</button>}
          <button type="button" aria-expanded={open === 'edit'} onClick={() => show('edit')}>Change the wording</button>
          {item.change_by_ai && !ai.state?.cant && !job?.working && <button type="button" aria-expanded={open === 'wish'} onClick={() => show('wish')}>Ask AI to change it…</button>}
          <button type="button" className="other" aria-expanded={open === 'reject'} onClick={() => show('reject')}>Reject…</button>
        </p>
      )}
      {item.sign && <p className="muted">{item.sign}</p>}
      {open === 'edit' && (
        <form className="fields" onSubmit={(e) => { e.preventDefault(); void save('/api/descriptions/edit', { text }, 'Saved. Nothing is signed yet.') }}>
          <Above said={said} />
          <div>
            <label htmlFor="wording">Your wording</label>
            <p id="wording-hint" className="muted small">Say what it means, for somebody who has never seen this model. Don't name a person.</p>
            <textarea ref={field} id="wording" rows={4} maxLength={1000} value={text} aria-describedby="wording-hint" onChange={(e) => setText(e.target.value)} />
          </div>
          <p className="buttons">
            <button type="submit" className="main" aria-disabled={busy}>{busy ? 'Saving…' : 'Save my wording'}</button>
            <button type="button" className="other" onClick={() => { setText(''); setSaid(''); setOpen('') }}>Cancel</button>
          </p>
        </form>
      )}
      {open === 'write' && item.write && (
        <form className="fields" onSubmit={(e) => { e.preventDefault(); void save('/api/descriptions/write', { text, was: '' }, 'Saved as written by a person. Nothing is signed yet.') }}>
          <Above said={said} />
          <div>
            <label htmlFor="own">Your description</label>
            <p id="own-hint" className="muted small">Say what it means, for somebody who has never seen this model. Don't name a person. It is marked as written by a person, without AI and without a source.</p>
            <textarea ref={field} id="own" rows={4} maxLength={1000} value={text} aria-describedby="own-hint" onChange={(e) => setText(e.target.value)} />
          </div>
          <p className="buttons">
            <button type="submit" className="main" aria-disabled={busy}>{busy ? 'Saving…' : 'Save my description'}</button>
            <button type="button" className="other" onClick={() => { setText(''); setSaid(''); setOpen('') }}>Cancel</button>
          </p>
        </form>
      )}
      {open === 'wish' && !answer && !job?.working && (
        <form className="fields" onSubmit={(e) => { e.preventDefault(); void asks('/change', { which: item.id, was: item.was, wish }) }}>
          <div>
            <label htmlFor="wish">What should be different?</label>
            <p id="wish-hint" className="muted small">For example: shorter, and without the word filing. AI changes the wording, and you pick which one to keep. What you type goes to {ai.state?.name || 'AI'} with the draft. It is kept only in this computer's log of what was sent to AI. Don't name a person.</p>
            <textarea ref={field} id="wish" rows={2} maxLength={300} value={wish} aria-describedby="wish-hint wish-left" onChange={(e) => setWish(e.target.value)} />
            <p id="wish-left" className="muted small">{300 - wish.length} characters left</p>
          </div>
          <p className="buttons">
            <button type="submit" className="main" aria-disabled={ai.busy}>{ai.busy ? 'Asking…' : 'Ask for a new wording'}</button>
            <button type="button" className="other" onClick={() => { setWish(''); setOpen('') }}>Cancel</button>
          </p>
        </form>
      )}
      {open === 'reject' && (
        <form className="fields" onSubmit={(e) => { e.preventDefault(); void save('/api/descriptions/reject', { reason }, 'The draft was rejected.') }}>
          <Above said={said} />
          <div>
            <label htmlFor="reason">Why it isn't right</label>
            <p id="reason-hint" className="muted small">This is kept and shown with the item. Don't name a person.</p>
            <textarea ref={field} id="reason" rows={3} maxLength={1000} value={reason} aria-describedby="reason-hint" onChange={(e) => setReason(e.target.value)} />
          </div>
          <p className="buttons">
            <button type="submit" className="main" aria-disabled={busy}>{busy ? 'Rejecting…' : 'Reject this draft'}</button>
            <button type="button" className="other" onClick={() => { setReason(''); setSaid(''); setOpen('') }}>Cancel</button>
          </p>
        </form>
      )}
      {open === 'sign' && step.is === 'pick' && (
        <div className="fields">
          <Above said={step.said} calm={step.calm} />
          <WhatChanged of={changed} />
          {other && <div {...marked(other, item.id)}><p><Mark c={other} /></p><dl className="change"><Before c={other} />{d && <div><dt>It says now</dt><dd className="text">{d.text}</dd></div>}</dl></div>}
          {problems.filter((p) => p.field !== 'role').map((p) => <p key={p.words} role="alert" className="notice">{upper(p.words)}</p>)}
          {d?.guess && <label className="tick"><input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} /> I checked this best guess, and it is right.</label>}
          <Roles id="one-" roles={item.roles} picked={role} pick={setRole} problems={problems.filter((p) => p.field === 'role')} label="The role you sign in" />
          <p className="buttons">
            <button type="button" className="main" aria-disabled={!!first || on.busy} aria-describedby="first" onClick={() => first || check()}>{on.busy ? 'Checking…' : 'Continue'}</button>
            <button type="button" className="other" onClick={() => show('')}>Cancel</button>
            <span id="first" className="small">{first || 'Nothing is signed yet.'}</span>
          </p>
        </div>
      )}
      {step.is !== 'pick' && <AfterPicking on={on} again={check} />}
    </section>
  )
}

/** A draft is never shown without where it comes from, and a best guess says so before its text. */
export function Draft({ draft: d }: { draft: DescriptionDraft }) {
  if (d.unread) return <section className="card unread"><h2>Draft</h2><p>{upper(d.unread)}</p></section>
  return (
    <>
      <section className="card">
        <h2>{d.written ? 'Written by a person' : 'Draft'}</h2>
        {d.earlier && <p><b>Made earlier: {d.by}, {momentDay(d.when)}. Not asked now.</b> It was made for the model {d.earlier}.</p>}
        {d.written && <p>{d.written}</p>}
        {d.guess && <p className="guess"><Icon path={RISK_ICON} /><span><b>Best guess.</b> {d.nothing_cited}</span></p>}
        <p className="text said">{d.text}</p>
        {d.edited && <p>{d.first ? <><b>A person changed the wording.</b> {d.by}'s first draft: <span className="text">“{d.first}”</span></> : <b>A person changed {d.by}'s wording.</b>}</p>}
        {d.reworded && <p><b>{d.reworded.by} changed the wording on {moment(d.reworded.when)}, because a person asked for it.</b>{d.reworded.from_person.length > 0 && ` These words come from that person, and not from a source: ${d.reworded.from_person.join(', ')}.`}</p>}
        {!d.earlier && <p className="muted small">{d.written ? 'Written' : `Made by ${d.by} (${d.ai})`} on {moment(d.when)}.</p>}
      </section>
      <div className="pair">
        <section className="card">
          <h2>What it is based on</h2>
          {d.guess || d.written ? <p>{d.written ? 'The person who wrote it. No source is cited.' : 'Nothing was cited.'}</p> : d.sources.map((s) => (
            <div key={s.kind + s.name + s.where} className="said">
              <h3>{s.kind}{s.name && `: ${s.name}`}</h3>
              <p className="text">“{s.text}”</p>
              <p className="muted small">{s.used_for && <>Used for: {s.used_for}. </>}{s.where && <>From {s.where}.</>}</p>
            </div>
          ))}
          {d.conflicts.length > 0 && <><h3>{d.by} noted that sources disagree</h3><ul>{d.conflicts.map((c) => <li key={c}>{c}</li>)}</ul></>}
          {!d.written && <details>
            <summary>What was sent to {d.by}</summary>
            <ul>{d.sent.map((s) => <li key={s}>{s}</li>)}</ul>
            <p>{d.never_sent}</p>
            {d.not_known && <p className="muted">{d.not_known}</p>}
            {d.sent_text && <details><summary>Every word that was sent</summary><pre className="sent" tabIndex={0} aria-label="What was sent">{d.sent_text}</pre></details>}
          </details>}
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
