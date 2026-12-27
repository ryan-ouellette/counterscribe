import { useCallback, useEffect, useState, type ReactNode } from 'react'
import mark from '../counterscribe-mark.svg'
import { ask, asProblem, isStopped, whenRead, type Problem, type Session } from './api'
import { Coverage, EVERYTHING } from './Coverage'
import { Decisions } from './Decisions'
import { MOTTO, NAME, RISK_ICON } from './generated/core'
import { COVERAGE, DECISIONS, toMap, usePlace, type Place } from './go'
import { Map } from './Map'
import { Failed, Icon } from './parts'
import { TablePage } from './TablePage'

export function App() {
  const [session, setSession] = useState<Session>()
  const [problem, setProblem] = useState<Problem>()
  const [decisions, setDecisions] = useState<number | null>(null)
  const [wanted, setWanted] = useState(EVERYTHING) // what Coverage shows, so going back to it finds it as it was
  const place = usePlace()

  const load = useCallback((signal?: AbortSignal) => {
    setProblem(undefined)
    ask<Session>('/api/session', {}, signal).then(setSession, (e) => isStopped(e) || setProblem(asProblem(e)))
  }, [])
  useEffect(() => {
    const stop = new AbortController()
    load(stop.signal)
    return () => stop.abort()
  }, [load])

  useEffect(() => whenRead((found) => setDecisions(found.decisions)), [])

  // Nothing is shown before it is known whether this is a practice copy
  if (problem) return <main><Failed title="The app couldn't start" problem={problem} again={() => load()} /></main>
  if (!session) return null
  return (
    <>
      <a className="skip" href="#content" onClick={(e) => { e.preventDefault(); document.getElementById('content')?.focus() }}>Skip to content</a>
      <header>
        {session.banner && <p className="banner"><Icon path={RISK_ICON} /> {session.banner}</p>}
        <div className="top">
          <div className="brand">
            <img src={mark} alt="" width="36" height="36" />
            <span className="name">{NAME}</span>
            <span className="motto">{MOTTO}</span>
          </div>
          <nav aria-label="Lineage">
            <span className="group" aria-hidden="true">Lineage</span>
            <Tab to={COVERAGE} on={place.screen === 'coverage'}>Coverage</Tab>
            <Tab to={toMap()} on={place.screen === 'map'}>Map</Tab>
            <Tab to={DECISIONS} on={place.screen === 'decisions'}>{decisions === null ? 'Decisions' : `Decisions (${decisions})`}</Tab>
          </nav>
          <p className="signer">
            {session.signer.problem ? `Nobody can sign: ${session.signer.problem}` : <>Signing as: <b>{session.signer.name}</b>, {session.signer.role}</>}
          </p>
        </div>
        {session.reads_only && <p className="reads-only">This is the real project, and it is only read here. {session.reads_only}</p>}
      </header>
      <main id="content" tabIndex={-1}>
        <Screen place={place} coverage={<Coverage wanted={wanted} setWanted={setWanted} />} />
      </main>
    </>
  )
}

function Screen({ place, coverage }: { place: Place; coverage: ReactNode }) {
  switch (place.screen) {
    case 'map': return <Map id={place.id} />
    case 'table': return <TablePage key={place.id} id={place.id} />
    case 'decisions': return <Decisions />
    default: return coverage
  }
}

function Tab({ to, on, children }: { to: string; on: boolean; children: ReactNode }) {
  return <a href={to} aria-current={on ? 'page' : undefined}>{children}</a>
}
