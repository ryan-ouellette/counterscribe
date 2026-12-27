import { useCallback, useEffect, useState } from 'react'
import mark from '../counterscribe-mark.svg'
import { ask, isStopped, words, type Session } from './api'
import { Coverage } from './Coverage'
import { MOTTO, NAME } from './generated/core'
import { Failed } from './parts'

export function App() {
  const [session, setSession] = useState<Session>()
  const [problem, setProblem] = useState('')

  const load = useCallback((signal?: AbortSignal) => {
    setProblem('')
    ask<Session>('/api/session', {}, signal).then(setSession, (e) => isStopped(e) || setProblem(words(e)))
  }, [])
  useEffect(() => {
    const stop = new AbortController()
    load(stop.signal)
    return () => stop.abort()
  }, [load])

  // Nothing is shown before it is known whether this is a practice copy
  if (problem) return <main><Failed title="The app couldn't start" problem={problem} again={() => load()} /></main>
  if (!session) return null
  return (
    <>
      <a className="skip" href="#content">Skip to content</a>
      <header>
        {session.banner && <p className="banner"><Warning /> {session.banner}</p>}
        <div className="top">
          <div className="brand">
            <img src={mark} alt="" width="36" height="36" />
            <span className="name">{NAME}</span>
            <span className="motto">{MOTTO}</span>
          </div>
          <nav aria-label="Lineage">
            <span className="group" aria-hidden="true">Lineage</span>
            <a href="#content" aria-current="page">Coverage</a>
          </nav>
          <p className="signer">
            {session.signer.problem ? `Nobody can sign: ${session.signer.problem}` : <>Signing as: <b>{session.signer.name}</b>, {session.signer.role}</>}
          </p>
        </div>
        {session.reads_only && <p className="reads-only">This is the real project, and it is only read here. {session.reads_only}</p>}
      </header>
      <main id="content" tabIndex={-1}>
        <Coverage />
      </main>
    </>
  )
}

function Warning() {
  return (
    <svg className="icon" viewBox="0 0 12 12" aria-hidden="true">
      <path d="M6 1.4 11.2 10.6H.8ZM6 4.8V7.2M6 8.9V9" />
    </svg>
  )
}
