import { useEffect, useState } from 'react'
import { ask, asProblem, isStopped, type Problem, type Text, type Texts } from './api'
import { Stands } from './Descriptions'
import { DESCRIPTIONS, PUBLISH, takeProving, toDescription } from './go'
import { Failed, plural, Title, Working } from './parts'
import { AfterPicking, Before, ByHand, Guess, Mark, marked, WhatChanged, where } from './Signing'
import { useSigningTexts } from './signingTexts'
import { Above, Result, Roles } from './Steps'

/** Several descriptions of one model, signed with one sign-in. The ones that are ready are picked already; a best guess never is.
 *  list: the list opens on this model again, with what was asked for. */
export function Together({ id, list }: { id: string; list: (show: string) => void }) {
  const [page, setPage] = useState<Texts>()
  const [problem, setProblem] = useState<Problem>()
  const [tries, setTries] = useState(0)
  const [out, setOut] = useState<string[]>([])            // ready, and taken out by this person
  const [ticked, setTicked] = useState<string[]>([])      // added by name
  const [role, setRole] = useState('')
  const readAgain = () => setTries((n) => n + 1)
  const on = useSigningTexts({ together: true, signed: readAgain, fresh: readAgain })
  useEffect(() => {
    const stop = new AbortController()
    ask<Texts>('/api/descriptions/together', { model: id }, stop.signal).then(
      (found) => { setProblem(undefined); setPage(found) },
      (e) => { if (!isStopped(e)) { setPage(undefined); setProblem(asProblem(e)) } })
    return () => stop.abort()
  }, [id, tries])
  const [which] = useState(takeProving)
  const [kept, setKept] = useState<string[]>()            // what was picked before the sign-in page
  useEffect(() => { if (which) void on.comeBack(which, (k) => { setKept(k.items); setTicked(k.ticked); setRole(k.role) }) }, [which])
  useEffect(() => { if (page && kept) { setOut(page.ready.filter((t) => !kept.includes(t.id)).map((t) => t.id)); setKept(undefined) } }, [page, kept])

  const picked = page ? [...page.ready.filter((t) => !out.includes(t.id)), ...page.look.filter((t) => ticked.includes(t.id))] : []
  const check = () => void on.check({ items: picked.map(({ id, was, after }) => ({ id, was, after })), ticked, role })
  const picking = on.step.is === 'pick'
  const toggle = (from: string[], set: (ids: string[]) => void, id: string) => { set(from.includes(id) ? from.filter((x) => x !== id) : [...from, id]); on.clear() }
  const wrong = (id: string) => (on.step.is === 'pick' ? on.step.problems.filter((p) => p.item === id).map((p) => p.words) : [])
  const general = on.step.is === 'pick' ? on.step.problems.filter((p) => !p.item && p.field !== 'role') : []
  const open = !!page && !page.cant
  const off = !picked.length ? 'Pick at least one.' : page && picked.length > page.largest ? `At most ${page.largest} can be signed at once.` : page?.roles.length && !role ? 'Choose the role you sign in.' : ''

  const changed = on.step.is === 'pick' ? on.step.changed : null
  const other = (id: string) => changed?.items.find((c) => c.id === id)
  useEffect(() => { if (changed) setTicked((now) => now.filter((id) => !changed.items.some((c) => c.id === id))) }, [changed]) // they ticked other words

  const row = (t: Text, is: boolean, change: () => void) => (
    <li key={t.id} {...marked(other(t.id), t.id)}>
      <label className="tick"><input type="checkbox" checked={is} disabled={!open || !picking} onChange={change} /><span><Mark c={other(t.id)} /> <b>{t.name}</b> <span className="muted">{where(t)}</span>{t.guess && <> <Stands as="guess">Best guess</Stands></>}</span></label>
      {other(t.id)?.old ? <dl className="change"><Before c={other(t.id)} /><div><dt>It says now</dt><dd className="text">{t.after}</dd></div></dl> : <p className="text">{t.after}</p>}
      {t.written && <ByHand />}
      {t.look.map((w) => <p key={w} className="small">To look at: {w}</p>)}
      <p className="small"><a href={toDescription(t.id)}>See what it is based on<span className="unseen">: {t.name}</span></a></p>
      {wrong(t.id).map((w) => <p key={w} className="wrong">{w}</p>)}
    </li>
  )
  return (
    <>
      <p className="way"><a href={DESCRIPTIONS} onClick={() => list('needs')}>Back to the list</a></p>
      <Title page="Sign several descriptions">Sign several descriptions</Title>
      <p className="muted">{page && `${page.model}. `}Each description gets its own line in the ledger.{page?.proves && ' One sign-in covers all of them.'}</p>
      <Working on={!page && !problem} what="Checking the drafts…" />
      {problem && <Failed title="The drafts couldn't be read" problem={problem} again={readAgain} />}
      {on.step.is === 'signed' && <Result title={on.step.count ? `${plural(on.step.count, 'description')} signed.` : 'They are signed.'}>They aren't in the model yet. <a href={PUBLISH}>Publish them</a>, or <a href={DESCRIPTIONS} onClick={() => list('waiting')}>see them in the list</a>.</Result>}
      {page?.cant && <p className="card">You can read these, but not sign them. {page.cant}</p>}
      {page && on.step.is !== 'signed' && (
        <section className="card">
          <h2>{picking ? 'Pick what you sign' : `${plural(picked.length, 'description')} picked`}</h2>
          {on.step.is === 'pick' && <Above said={on.step.said} calm={on.step.calm} />}
          <WhatChanged of={changed} />
          {general.map((p) => <p key={p.words} role="alert" className="notice">{p.words}.</p>)}
          {picking && (
            <>
              {!page.ready.length && !page.look.length && <p>No draft can be signed now.</p>}
              {page.ready.length > 0 && <><h3><Stands as="ready">{`${page.ready.length} ready`}</Stands></h3>
                <ul className="texts-to-pick">{page.ready.map((t) => row(t, !out.includes(t.id), () => toggle(out, setOut, t.id)))}</ul></>}
              {page.look.length > 0 && <><h3><Stands as="guess">{`${page.look.length} to look at first`}</Stands></h3>
                {page.look.some((t) => t.guess) && <Guess>Nothing that was sent to the AI says what these hold. Tick only the ones you checked yourself.</Guess>}
                <ul className="texts-to-pick">{page.look.map((t) => row(t, ticked.includes(t.id), () => toggle(ticked, setTicked, t.id)))}</ul></>}
              {open && <Roles id="together-" roles={page.roles} picked={role} pick={(r) => { setRole(r); on.clear() }} problems={on.step.is === 'pick' ? on.step.problems.filter((p) => p.field === 'role') : []} label="The role you sign in" />}
              {open && (
                <p className="buttons">
                  <button type="button" className="main" aria-disabled={!!off || on.busy} aria-describedby="off" onClick={() => off || check()}>{on.busy ? 'Checking…' : `Read ${picked.length === 1 ? 'it' : `all ${picked.length}`} and sign`}</button>
                  <span id="off" className="small">{off || 'Next you see every text in full. Nothing is signed yet.'}</span>
                </p>
              )}
            </>
          )}
          <AfterPicking on={on} again={check} />
        </section>
      )}
      {page && page.left_out.length > 0 && (
        <section className="card">
          <h2>Left out</h2>
          <ul>{page.left_out.map((x) => <li key={x.id} {...marked(other(x.id), x.id)}><Mark c={other(x.id)} /> <a href={toDescription(x.id)}>{x.name}</a>: {x.why}</li>)}</ul>
        </section>
      )}
    </>
  )
}
