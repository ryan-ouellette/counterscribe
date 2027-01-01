import { useEffect, useRef, useState } from 'react'
import { asProblem, Problem, send, type Session } from './api'
import { BUTTON, WHY, type Why } from './signingIn'
import { leaving, whyNot, wantedPlace } from './go'
import { NAME } from './generated/core'
import { upper } from './parts'

const NAMELESS = 'a person without a name'

/** What somebody who isn't signed in sees in place of every screen. taken: it took a screen's place, so the keyboard's place moves here. */
export function SignIn({ state, taken }: { state: 'out' | 'ended'; taken: boolean }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<Problem>()
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    document.title = `Sign in | ${NAME}`
    if (taken) heading.current?.focus()
  }, [taken])

  const go = async () => {
    if (busy) return
    setBusy(true)
    setFailed(undefined)
    try {
      const { to } = await send<{ to: string }>('/auth/in', { back: wantedPlace() })
      leaving() // so the browser's Back button finds a page that says what happened
      window.location.assign(to)
    } catch (e) {
      setFailed(asProblem(e))
      setBusy(false)
    }
  }

  // Coming back here with Back can find this page as it was left, still waiting
  useEffect(() => {
    const again = () => setBusy(false)
    window.addEventListener('pageshow', again)
    return () => window.removeEventListener('pageshow', again)
  }, [])

  const why: Why = whyNot() ?? state
  return (
    <section className="card sign-in">
      <h1 ref={heading} tabIndex={-1}>Sign in</h1>
      {failed
        ? <div role="alert">{failed.why === 'unreachable' ? WHY.unreachable.map((w) => <p key={w}>{w}</p>) : <p className="problem">{upper(failed.message)}</p>}</div>
        : WHY[why].map((w) => <p key={w}>{w}</p>)}
      <p><button type="button" className="main" aria-disabled={busy} onClick={go}>{busy ? 'Opening the sign-in page…' : BUTTON}</button></p>
      <p className="muted small">Your password is typed on the sign-in service's own page, never here.</p>
    </section>
  )
}

/** The only page for somebody who signed in and has no role here. The service gives this page their own name, so a wrong account shows, and nothing else. */
export function NoAccess({ name, left }: { name: string; left: () => void }) {
  useEffect(() => { document.title = `No access | ${NAME}` }, [])
  return (
    <section className="card sign-in">
      <h1>You don't have access.</h1>
      <p>Ask your administrator.</p>
      <p>You are signed in as <b>{name || NAMELESS}</b>. If that is the wrong account, sign out and use another.</p>
      <Leave left={left} />
    </section>
  )
}

/** The only page while the real project's sign-in settings lack something. It names settings and never shows a value. */
export function NotSetUp({ lacking }: { lacking: string[] }) {
  useEffect(() => { document.title = `Not set up | ${NAME}` }, [])
  return (
    <section className="card sign-in">
      <h1>Signing in isn't set up yet.</h1>
      <p>This is the real project. Until everything below is there, nothing of it is shown and nothing can be signed.</p>
      <h2>Missing</h2>
      <ul className="lacking">{lacking.map((line) => { const [, what, why] = /^([\w.]+): (.*)$/s.exec(line) ?? ['', '', line]; return <li key={line}>{what && <b>{what}</b>}{what && ': '}{why}.</li> })}</ul>
      <p>The settings are in <b>governance/organization.yml</b>. Correct them, stop the app in the window it was started from, and start it again.</p>
    </section>
  )
}

/** Who is signed in, and the way out. */
export function Who({ session, left }: { session: Session; left: () => void }) {
  const { signer, sign_in } = session
  const name = <b>{sign_in!.name || NAMELESS}</b>
  return (
    <div className="signer">
      <p>{signer.problem ? <>Signed in as: {name}, {sign_in!.roles.join(' and ')}</> : <>Signing as: {name}, {signer.role}</>}</p>
      <Leave left={left} />
    </div>
  )
}

function Leave({ left }: { left: () => void }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const leave = async () => {
    if (busy) return
    setBusy(true)
    setFailed(false)
    try {
      const { to } = await send<{ to: string }>('/auth/out', {})
      if (to) window.location.assign(to)
      else left()
    } catch {
      setFailed(true)
      setBusy(false)
    }
  }
  return (
    <>
      <button type="button" className="quiet" aria-disabled={busy} onClick={leave}>{busy ? 'Signing out…' : 'Sign out'}</button>
      {failed && <p role="alert">You are still signed in: the app didn't answer. Try again.</p>}
    </>
  )
}
