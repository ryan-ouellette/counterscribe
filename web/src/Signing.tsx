import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { ChangedText, Text, TextsChanged, TextsConfirm } from './api'
import { RISK_ICON } from './generated/core'
import { toDescription } from './go'
import { CHANGED_ICON, Icon, upper } from './parts'
import type { SigningTexts } from './signingTexts'

// What signing one description and signing several show alike, once it was checked

/** Its heading gets the keyboard's place when a person's press brought the step up. */
function Step({ on, title, children }: { on: SigningTexts; title: string; children?: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { if (on.moves) heading.current?.focus() }, [on.moves])
  return <div className="step"><h3 ref={heading} tabIndex={-1}>{title}</h3>{children}</div>
}

/** Every step after something was picked. again: check the same once more. */
export function AfterPicking({ on, again }: { on: SigningTexts; again: () => void }) {
  const { step } = on
  if (step.is === 'confirm') return <Check key={step.confirm.token} on={on} c={step.confirm} changed={step.changed} />
  if (step.is === 'writing') return <Step on={on} title="You proved that it's you. Signing…" />
  if (step.is === 'stopped') return (
    <Step on={on} title={step.said}>
      <p className="buttons">
        <button type="button" aria-disabled={on.busy} onClick={again}>{on.busy ? 'Checking…' : 'Check again'}</button>
        <button type="button" className="other" onClick={on.back}>Back</button>
      </p>
    </Step>
  )
  if (step.is === 'unknown') return (
    <Step on={on} title="We don't know if this was signed.">
      <p role="status">
        {step.looking ? 'Looking in the ledger…' : step.forgotten ? 'The app no longer knows this check, so it can’t tell. Open the list: it shows what is signed.'
          : `${step.why} Then look again. Nothing is sent a second time.`}
      </p>
      {!step.looking && <p className="buttons"><button type="button" onClick={() => on.look(step.token)}>Look again</button></p>}
    </Step>
  )
  return null
}

/** Said before its text, so nobody reads a best guess as anything else. */
export const Guess = ({ children = 'Nothing that was sent to the AI says what this holds.' }: { children?: string }) => (
  <p className="guess"><Icon path={RISK_ICON} /><span><b>Best guess.</b> {children}</span></p>
)

/** As plainly: no AI and no source stands behind these words. */
export const ByHand = () => <p className="small"><b>Written by a person, without AI.</b> It cites no source.</p>

const place = (id: string) => `item-${id}`
/** Where a name in the message leads: to its item on this page, or to the item's own page when it isn't in the list any more. */
function To({ c }: { c: ChangedText }) {
  return (
    <a href={toDescription(c.id)} onClick={(e) => {
      const there = document.getElementById(place(c.id))
      if (!there) return
      e.preventDefault()
      there.scrollIntoView({ block: 'center' })
      there.focus({ preventScroll: true })
    }}>{c.name}</a>
  )
}
/** Why nothing was signed: which descriptions changed, each by its name and table. */
export function WhatChanged({ of }: { of?: TextsChanged | null }) {
  if (!of) return null
  const [first, ...more] = of.items
  const rest = of.rest.map((r) => <p key={r}>{r}</p>)
  if (first && !more.length) return <div role="alert" className="notice"><p>Nothing was signed. {first.start}<To c={first} /> ({first.where}){first.end} {!rest.length && of.last}</p>{rest}{rest.length > 0 && <p>{of.last}</p>}</div>
  return (
    <div role="alert" className="notice">
      <p>Nothing was signed.{first && ` ${of.items.length} descriptions changed ${of.since}:`}</p>
      {first && <ul>{of.items.map((c) => <li key={c.id}><span><To c={c} /> ({c.where}): {c.short}</span></li>)}</ul>}
      {rest}
      <p>{of.last}</p>
    </div>
  )
}
/** What a changed item has on itself, so the message and the item can't be mistaken for another: its place, a border, and the word with its icon. */
export const marked = (c: ChangedText | undefined, id: string) => ({ id: place(id), tabIndex: -1, className: c && 'changed' })
export const Mark = ({ c }: { c?: ChangedText }) => (c ? <span className="status look-broken"><Icon path={CHANGED_ICON} />Changed</span> : null)
export const Before = ({ c }: { c?: ChangedText }) => (c?.label && c.old ? <div><dt>{c.label}</dt><dd className="text before">{c.old}</dd></div> : null)

/** One description in full: what the model says now, and what would be signed. */
export function NowAndAfter({ of: t, c }: { of: Text; c?: ChangedText }) {
  return (
    <dl className="change">
      <div><dt>In the model now</dt><dd className={t.now ? 'text' : 'muted'}>{t.now || 'Nothing'}</dd></div>
      <Before c={c} />
      <div><dt>You sign</dt><dd className="text"><b>{t.after}</b>{t.edited && <span className="muted small"> The wording was changed by a person.</span>}</dd></div>
    </dl>
  )
}

export const where = (t: Text) => `${upper(t.kind)}${t.table && ` in ${t.table}`}`

function Check({ on, c, changed }: { on: SigningTexts; c: TextsConfirm; changed?: TextsChanged | null }) {
  const other = (id: string) => changed?.items.find((x) => x.id === id)
  const [ticked, setTicked] = useState(false)
  const n = c.items.length
  const all = on.together ? (n === 1 ? 'this one' : `all ${n}`) : 'this'
  const verb = on.together ? (n === 1 ? 'sign it' : `sign all ${n}`) : 'sign'
  return (
    <Step on={on} title={on.together ? `You are about to sign ${n} ${n === 1 ? 'description' : 'descriptions'}` : 'You are about to sign this description'}>
      <WhatChanged of={changed} />
      {on.together ? (
        <ol className="signing">
          {c.items.map((t) => (
            <li key={t.id} {...marked(other(t.id), t.id)}>
              <p className="head"><Mark c={other(t.id)} /> <b>{t.name}</b> <span className="muted">{where(t)}</span> <a href={toDescription(t.id)}>Open<span className="unseen"> {t.name}</span></a></p>
              {t.guess && <Guess />}{t.written && <ByHand />}
              <NowAndAfter of={t} c={other(t.id)} />
            </li>
          ))}
        </ol>
      ) : c.items.map((t) => <div key={t.id} {...marked(other(t.id), t.id)}><div className="fields">{other(t.id) && <p><Mark c={other(t.id)} /></p>}{t.guess && <Guess />}{t.written && <ByHand />}<NowAndAfter of={t} c={other(t.id)} /></div></div>)}
      <form className="fields" noValidate onSubmit={(e) => { e.preventDefault(); if (ticked) on.confirm(c) }}>
        <p>Signing as <b>{c.signer.name}</b>, {c.signer.role}. This goes into the ledger. It changes nothing in the model yet.</p>
        <label className="tick"><input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} /> I have read {all}, and I am signing {on.together && n > 1 ? 'them' : 'it'}.</label>
        {c.proves && <p id="proves">{on.together
          ? 'Next you sign in again, to prove that it’s you. One sign-in covers exactly this list. If one of them changes meanwhile, none is signed.'
          : 'Next you sign in again, to prove that it’s you. Your proof is good for this description only.'}</p>}
        <p className="buttons">
          <button type="submit" className="main" aria-disabled={!ticked || on.busy} aria-describedby={c.proves ? 'proves why' : 'why'}>
            {c.proves ? (on.busy ? 'Opening the sign-in page…' : `Prove it's me and ${verb}`) : on.busy ? 'Signing…' : upper(verb)}
          </button>
          <button type="button" className="other" onClick={() => on.busy || on.back()}>Cancel</button>
          <span id="why" className="small">{ticked ? `This check can be used for ${c.minutes} minutes${c.proves ? ', the time on the sign-in page included' : ''}.` : 'To sign: tick the box.'}</span>
        </p>
      </form>
    </Step>
  )
}
