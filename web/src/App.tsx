import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import mark from '../counterscribe-mark.svg'
import { ask, asProblem, isStopped, useNewest, whenRead, whenSignedOut, whenWaiting, Problem, type Session } from './api'
import { Coverage, EVERYTHING } from './Coverage'
import { Decisions } from './Decisions'
import { Description } from './Description'
import { Descriptions, NEEDS } from './Descriptions'
import { MOTTO, NAME, RISK_ICON } from './generated/core'
import { arrived, COVERAGE, DECISIONS, DESCRIPTIONS, PUBLISH, toMap, TRAIL, usePlace, type Place } from './go'
import { Map } from './Map'
import { Failed, Icon, People } from './parts'
import { NoAccess, NotSetUp, SignIn, Who } from './SignIn'
import { NO_ACCESS } from './signingIn'
import { Publish } from './Publish'
import { TablePage } from './TablePage'
import { showIn } from './times'
import { Together } from './Together'
import { Trail } from './Trail'

export function App() {
  const [session, setSession] = useState<Session>()
  const [problem, setProblem] = useState<Problem>()
  const [decisions, setDecisions] = useState<number | null>(null)
  const [waits, setWaits] = useState<number | null>(null)
  const [wanted, setWanted] = useState(EVERYTHING) // what Coverage shows, so going back to it finds it as it was
  const [listed, setListed] = useState(NEEDS)
  const asked = usePlace()

  const newest = useNewest()
  const load = useCallback(() => {
    setProblem(undefined)
    ask<Session>('/api/session', {}, newest()).then(
      (found) => { const cant = showIn(found.time_zone); setProblem(cant ? new Problem(cant) : undefined); setSession(found) },
      (e) => isStopped(e) || setProblem(asProblem(e)))
  }, [newest])
  useEffect(load, [load])

  // Nobody is signed in any more: every screen goes at once, and the service says why
  const shown = useRef(false)
  const start = useCallback(() => { setSession(undefined); setDecisions(null); setWaits(null); load() }, [load])
  useEffect(() => whenSignedOut(start), [start])
  useEffect(() => {
    const back = (e: PageTransitionEvent) => { if (e.persisted) start() } // the browser kept this page as it was, and somebody may have signed out since
    window.addEventListener('pageshow', back)
    return () => window.removeEventListener('pageshow', back)
  }, [start])
  const state = session?.sign_in?.state ?? 'in'
  useEffect(() => { if (problem?.why === NO_ACCESS) arrived() }, [problem])
  useEffect(() => { if (session && state === 'in') { shown.current = true; arrived() } }, [session, state])

  useEffect(() => whenRead((found) => setDecisions(found.decisions)), [])
  useEffect(() => whenWaiting(setWaits), [])

  // Nothing is shown before it is known whether this is a practice copy
  if (problem?.why === NO_ACCESS) return (
    <>
      <header><div className="top"><Brand /></div></header>
      <main id="content" tabIndex={-1}><NoAccess name={problem.name} left={start} /></main>
    </>
  )
  if (problem) return <main><Failed title="The app couldn't start" problem={problem} again={load} /></main>
  if (!session) return null
  if (session.lacking) return (
    <>
      <header><div className="top"><Brand /></div></header>
      <main id="content" tabIndex={-1}><NotSetUp lacking={session.lacking} /></main>
    </>
  )
  const { sign_in, signer } = session
  const place: Place = asked.screen === 'trail' && !sign_in?.trail ? { screen: 'coverage', id: '' } : asked // as for any address that doesn't exist
  if (state !== 'in') return (
    <>
      <header>
        {session.banner && <Banner>{session.banner}</Banner>}
        <div className="top"><Brand /></div>
      </header>
      <main id="content" tabIndex={-1}><SignIn state={state} taken={shown.current} /></main>
    </>
  )
  return (
    <People value={!!sign_in}>
      <a className="skip" href="#content" onClick={(e) => { e.preventDefault(); document.getElementById('content')?.focus() }}>Skip to content</a>
      <header>
        {session.banner && <Banner>{session.banner}</Banner>}
        <div className="top">
          <Brand />
          <nav aria-label="Main">
            <span className="group" aria-hidden="true">Lineage</span>
            <Tab to={COVERAGE} on={place.screen === 'coverage'}>Coverage</Tab>
            <Tab to={toMap()} on={place.screen === 'map'}>Map</Tab>
            <Tab to={DECISIONS} on={place.screen === 'decisions'}>{decisions === null ? 'Decisions' : `Decisions (${decisions})`}</Tab>
            <span className="group" aria-hidden="true">Descriptions</span>
            <Tab to={DESCRIPTIONS} on={place.screen === 'descriptions' || place.screen === 'together'}>Models</Tab>
            <Tab to={PUBLISH} on={place.screen === 'publish'}>{waits === null ? 'Publish' : `Publish (${waits})`}</Tab>
            {sign_in?.trail && <span className="group" aria-hidden="true">Admin</span>}
            {sign_in?.trail && <Tab to={TRAIL} on={place.screen === 'trail'}>Audit trail</Tab>}
          </nav>
          {sign_in ? <Who session={session} left={start} /> : (
            <p className="signer">
              {signer.problem ? `Nobody can sign: ${signer.problem}` : <>Signing as: <b>{signer.name}</b>, {signer.role}</>}
            </p>
          )}
        </div>
        {session.reads_only && <p className="reads-only">This is the real project, and it is only read here. {session.reads_only}</p>}
        {sign_in && (signer.problem || sign_in.off) && <p className="reads-only">{signer.problem ? <>You can look, but you can't sign: {signer.problem}.</> : sign_in.off}</p>}
      </header>
      <main id="content" tabIndex={-1}>
        <Screen place={place} list={(model, show) => setListed({ ...NEEDS, model, show })} coverage={<Coverage wanted={wanted} setWanted={setWanted} />} descriptions={<Descriptions wanted={listed} setWanted={setListed} />} />
      </main>
    </People>
  )
}

function Banner({ children }: { children: string }) {
  return <p className="banner"><Icon path={RISK_ICON} /> {children}</p>
}

function Brand() {
  return (
    <div className="brand">
      <img src={mark} alt="" width="36" height="36" />
      <span className="name">{NAME}</span>
      <span className="motto">{MOTTO}</span>
    </div>
  )
}

function Screen({ place, list, coverage, descriptions }: { place: Place; list: (model: string, show: string) => void; coverage: ReactNode; descriptions: ReactNode }) {
  switch (place.screen) {
    case 'map': return <Map id={place.id} />
    case 'table': return <TablePage key={place.id} id={place.id} />
    case 'decisions': return <Decisions />
    case 'descriptions': return place.id ? <Description key={place.id} id={place.id} /> : descriptions
    case 'together': return <Together key={place.id} id={place.id} list={(show) => list(place.id, show)} />
    case 'publish': return <Publish />
    case 'trail': return <Trail />
    default: return coverage
  }
}

function Tab({ to, on, children }: { to: string; on: boolean; children: ReactNode }) {
  return <a href={to} aria-current={on ? 'page' : undefined}>{children}</a>
}
