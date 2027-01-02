import { Fragment, useCallback, useId, useLayoutEffect, useRef, useState } from 'react'
import type { Box, Drawn, Part, Scene } from './api'
import { toTable } from './go'
import { ACCEPTED_ICON, LEGEND, RISK_ICON } from './generated/core'
import { Icon, Status, upper } from './parts'
import { local } from './times'

const LEAST = 0.2
const MOST = 3
const READABLE = 0.85 // a picture never starts smaller than this: it scrolls instead

/** A map, drawn or as a list. Both show the same boxes and links. A narrow window starts with the list. */
export function Picture({ picture, title }: { picture: Drawn; title: string }) {
  const [list, setList] = useState(() => window.matchMedia('(max-width: 48rem)').matches)
  const frame = useRef<HTMLDivElement>(null)
  const [scale, setScale] = useState(1)
  const drawnAt = useRef(0)
  const { scene } = picture
  const heading = useId()

  const fitting = useCallback(() => Math.min(1, frame.current!.clientWidth / scene.width), [scene.width])
  useLayoutEffect(() => {
    if (list) return
    drawnAt.current = 0
    setScale(Math.max(READABLE, fitting()))
  }, [list, fitting])
  // zooming keeps the middle of what you see where it is
  useLayoutEffect(() => {
    const box = frame.current
    if (box && drawnAt.current) {
      const by = scale / drawnAt.current
      box.scrollTo((box.scrollLeft + box.clientWidth / 2) * by - box.clientWidth / 2, (box.scrollTop + box.clientHeight / 2) * by - box.clientHeight / 2)
    }
    drawnAt.current = scale
  }, [scale])
  const zoom = (by: number) => setScale((s) => Math.min(MOST, Math.max(LEAST, s * by)))

  return (
    <section className="picture" aria-labelledby={heading}>
      <div className="tools">
        <h2 id={heading}>{title}</h2>
        {!list && (
          <span className="buttons" role="group" aria-label="Zoom">
            <span className="muted small" aria-live="polite">{Math.round(scale * 100)}%</span>
            <button type="button" aria-label="Zoom out" onClick={() => zoom(0.8)}>−</button>
            <button type="button" aria-label="Zoom in" onClick={() => zoom(1.25)}>+</button>
            <button type="button" onClick={() => setScale(Math.max(LEAST, fitting()))}>Fit</button>
          </span>
        )}
        <span className="switch" role="group" aria-label="Show as">
          <button type="button" aria-pressed={!list} onClick={() => setList(false)}>Picture</button>
          <button type="button" aria-pressed={list} onClick={() => setList(true)}>List</button>
        </span>
      </div>
      {list ? <AsList picture={picture} /> : (
        <>
          <div className="frame" ref={frame} tabIndex={0} role="group" aria-label={`${scene.title}. The arrow keys scroll it. List shows the same as text.`}>
            <Drawing scene={scene} scale={scale} />
          </div>
          <Legend />
        </>
      )}
    </section>
  )
}

function Drawing({ scene, scale }: { scene: Scene; scale: number }) {
  return (
    <svg className="lin" role="group" aria-label={scene.title} width={Math.round(scene.width * scale)} height={Math.round(scene.height * scale)}
      viewBox={`0 0 ${scene.width} ${scene.height}`}>
      {scene.parts.map((p, i) => <Piece key={i} p={p} />)}
    </svg>
  )
}

/** Every word is given to React as text, so a name can only ever be shown. */
function Piece({ p }: { p: Part }) {
  switch (p.is) {
    case 'words': return <text className={p.look} x={p.x} y={p.y}>{local(p.text)}</text>
    case 'rect': return <rect x={p.x} y={p.y} width={p.wide} height={p.tall} rx={p.round} />
    case 'icon': return <path className="i" transform={`translate(${p.x} ${p.y})`} d={p.path} />
    case 'line': return <><path className={`e ${p.look}`} d={p.path} /><path className={`a ${p.look}`} d={p.head} /></>
    case 'group': {
      const box = <g className={p.look}>{p.title && <title>{local(p.title)}</title>}{p.parts.map((q, i) => <Fragment key={i}><Piece p={q} />{' '}</Fragment>)}</g>
      return p.opens ? <a href={toTable(p.opens)} aria-label={p.says && local(p.says)}>{box}</a> : box
    }
  }
}

function AsList({ picture }: { picture: Drawn }) {
  return (
    <div className="columns">
      {picture.columns.map((c, i) => (
        <div key={i}>
          <h3>{upper(c.heading)}</h3>
          <ul>{c.boxes.map((b, j) => <ListBox key={j} b={b} />)}</ul>
        </div>
      ))}
    </div>
  )
}

function ListBox({ b }: { b: Box }) {
  return (
    <li className={b.gap ? 'gap' : undefined}>
      <p><b>{b.gap && 'Gap: '}{b.opens ? <a href={toTable(b.opens)}>{b.name}</a> : b.name}</b></p>
      {b.status && <p><Status status={b.status} /></p>}
      {b.what && <p className="small muted">{upper(local(b.what))}{b.native && ', native SQL'}</p>}
      {b.mark && <p className="decision">{b.risk && <Icon path={b.risk === 'risk' ? RISK_ICON : ACCEPTED_ICON} />}{upper(local(b.mark))}</p>}
      {b.fed_by.length > 0 && <p className="small">Fed by: {b.fed_by.join('; ')}</p>}
    </li>
  )
}

function Legend() {
  return (
    <ul className="legend" aria-label="What the lines and boxes mean">
      {LEGEND.map(({ words, scene }) => (
        <li key={words}>
          <svg className="lin" width={scene.width} height={scene.height} aria-hidden="true">{scene.parts.map((p, i) => <Piece key={i} p={p} />)}</svg>
          {words}
        </li>
      ))}
      <li><b className="sql">Native SQL</b> logic written inside the model</li>
    </ul>
  )
}
