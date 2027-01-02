import { useCallback, useEffect, useRef, useState } from 'react'
import type { State } from './proving'

// The service's answers, and the one way to ask for them. What a status means and what may be done is decided there, never here.

export interface Session {
  practice: boolean
  time_zone: string            // what every time is shown in: local, or the name of one time zone for everybody
  banner: string
  reads_only: string
  signer: { name: string; role: string; problem: string }
  lacking?: string[]           // only on the real project, while signing in to it isn't set up yet: what is missing. There is nothing else then
  sign_in?: { state: 'in' | 'out' | 'ended'; name: string; roles: string[]; off: string; trail?: true }    // only where people sign in. trail: only for an Admin. off: why nothing can be signed, or ''
}

export interface Model {
  id: string
  name: string
  scanned: boolean
  tables: number
  attention: number
  accepted: number
  by_owner: number
  counts: { status: string; tables: number }[]
}

export interface Table {
  id: string
  table: string
  status: string
  attention: boolean
  stops_at: string[]
  comes_from: string
  reason: string
  owner: string
  personal: boolean
  decision: string
  not_counted: string[]
}

/** One piece of a drawn map: where it goes is worked out in Python (lineage_scene.py). */
export type Part =
  | { is: 'words'; look: string; x: number; y: number; text: string }
  | { is: 'rect'; x: number; y: number; wide: number; tall: number; round: number }
  | { is: 'icon'; x: number; y: number; path: string }
  | { is: 'line'; look: string; path: string; head: string }
  | { is: 'group'; look: string; title: string; opens: string; says: string; parts: Part[] }

export interface Scene { title: string; width: number; height: number; parts: Part[] }

export interface Box {
  name: string
  what: string
  native: boolean
  status: string
  gap: boolean
  risk: string
  mark: string
  opens: string
  fed_by: string[]
}

export interface Drawn { scene: Scene; columns: { heading: string; boxes: Box[] }[]; empty: boolean }

/** Which reading an answer is from. Every answer about lineage has it. only_yours: said where something is left out for this person. no_models: said when
 *  they have access to no model at all. Both are '' otherwise, and neither says how much there is. */
export interface Read { read: string; read_at: string; decisions: number | null; only_yours: string; no_models: string }

export interface MapAnswer extends Read {
  choices: { id: string; group: string; name: string }[]
  id: string
  name: string
  picture: Drawn | null
  unread: string
}

/** One signed decision, as the service last said it is. */
export interface Signed {
  id: string
  kind: string
  about: string
  filled_from: string[]
  words: string
  source_kind: string
  team: string
  state: string
  counts: boolean
  role: string
  signed_at: string
  until: string
  times: number
  remarks: string[]
}

export interface Decision extends Signed {
  tables: { id: string; name: string; model: string }[]
  withdraw: string[] | null    // why not; empty when nothing is against it, and null when there is nothing to withdraw
  again: string[] | null
  here: boolean                // whether what has no reason against it can be done on this screen
  roles: string[]              // the ones to choose from, when this person could withdraw it in several
}

export interface TablePage extends Table, Read {
  model: string
  model_id: string
  picture: Drawn | null
  unread: string
  why: string[]
  sources: string[]
  remarks: string[]
  matters: string
  uses: { words: string; items: string[] }[]
  todo: string[]
  in_settings: string[]
  built: { name: string; maybe: string; answers: { question: string; answer: string; why: string }[] }[]
  signed: Decision[]
  nobody: string
  cant_accept: string
  actions: { kind: string; name: string; why_not: string[]; ready: boolean; old: string; places: Place[]; roles: string[] }[]
  form: { source_kinds: string[]; teams: string[]; first_day: string; last_day: string } | null
}

/** A place where a chain stops, or a table to pick for a link. */
export interface Place { id: string; name: string }
export type Places = List<Place> & { note: string }

/** What a person filled in. Every ID is one the service gave. */
export interface Draft { place: string; sources: Place[]; words: string; source_kind: string; team: string; until: string; role: string }

/** What was signed, as the form it came from. title: the form's, after Sign again. wrong: the answers that no longer fit. */
export interface Again extends Omit<Draft, 'role'> { id: string; kind: string; title: string; signed_at: string; remarks: string[]; wrong: Review['problems'] }

/** A form after it was checked: what is wrong, or what is about to be signed or withdrawn and what it changes. decisions: every signed one, as it is now. */
export interface Review { problems: { field: string; words: string }[]; confirm: Confirm | null; decisions: Signed[] }
export interface Confirm {
  token: string
  name: string
  names: string                // what it is the name of: a table, or a place
  minutes: number
  kind: string
  signs: string[]
  notes: string[]
  signer: { name: string; role: string }
  proves: boolean              // whether they sign in again for it
  real: string                 // on the real project: that it goes into the real ledger. Empty in a practice copy
  changes: { table: string; now: Said; after: Said }[]
}
export interface Said { status: string; mark: string }

export type Written = { result: 'signed' | 'withdrawn'; decision?: string } | { result: 'old' | 'used' | 'not confirmed' | 'busy' | 'down' | 'refused' | 'not proved' | 'proof too old' | 'no trail' | 'clocks' }
  | { result: 'changed'; changed: string[]; review: Review }
/** On the way to the sign-in page, or why not. */
export type Proving = { result: 'prove'; to: string; which: string } | Exclude<Written, { result: 'signed' | 'withdrawn' }>
/** What waited for a proof: how that went, what was typed, and what was about to be written. */
export interface Waiting { state: State; claims: string[]; confirm: Confirm | null; kept: Draft & { kind: string; decision: string; open: string } }
export interface Looked { result: 'signed' | 'not signed' | 'withdrawn' | 'not withdrawn' | 'unknown' }

export interface DecisionsAnswer extends Read {
  groups: { name: string; means: string; items: Decision[] }[]
  nobody: string
  problem: string
}

export interface List<Item> extends Read {
  items: Item[]
  total: number
  next: number | null
}

/** How an item's description stands, and its draft. group and draft are words the service chose from a closed list (description_screens.py). */
export interface Described {
  id: string                   // empty when it can't be opened
  name: string
  table: string
  kind: string
  group: 'needs' | 'unsigned' | 'waiting' | 'signed' | 'look'
  said: string
  why: string
  draft: 'none' | 'ready' | 'guess' | 'written' | 'work' | 'rejected'
  draft_said: string
  earlier?: { by: string; when: string } | null      // in the list: made before today, by which AI
}

export interface DescriptionsAnswer {
  models: { id: string; name: string; total: number; unread: string; counts: { group: string; said: string; items: number }[] }[]
  model: string
  together: string             // the model's ID when several of its descriptions can be signed at once here, or ''
  items: Described[]
  ask: AskFor | null           // whether AI can be asked about this model from here, and about which items
  made_earlier: { by: string; when: string }[]
  total: number
  next: number | null
  problem: string
  gone: number
  read_at: string
  only_yours: string
  no_models: string
}

export interface AskFor { off: string; items: { id: string; name: string; table: string; kind: string }[] }
/** Another wording for a draft, before somebody kept it. from_person: what only their own request says. from_nobody: what nothing says. */
export interface AiAnswer { token: string; text: string; was: string; problems: string[]; warnings: string[]; from_person: string[]; from_nobody: string[]; sent: string }
/** This person's newest request. words: how it goes, as the service says it. */
export interface AiJob { kind: 'draft' | 'change'; which: string; working: boolean; stopping: boolean; how: string; words: string; saved: number; left: string[]; not_drafted: { id: string; name: string; why: string }[]; answer: AiAnswer | null }
/** off: why this person can't ask at all. cant: why nobody can now. busy: somebody else's request. earlier: drafts made earlier that can be shown, only while AI can't be used. */
export interface AiState { off: string; cant: string; name: string; busy: string; job: AiJob | null; earlier: number }
export type AiStarted = { result: 'asked'; state: AiState } | { result: 'not asked'; words: string }
export interface AiWhat { problem_words: string; requests: { table: string; items: number; text: string }[]; held_back: { why: string; count: number }[] }

export interface DescriptionDraft {
  how: Described['draft']
  unread: string
  text: string
  guess: boolean
  edited: boolean
  written: string              // a person wrote it, without AI
  reworded: { by: string; when: string; from_person: string[] } | null
  first: string
  by: string
  ai: string
  when: string
  earlier: string
  sources: { kind: string; name: string; where: string; text: string; used_for: string }[]
  nothing_cited: string
  sent: string[]
  sent_text: string            // word for word, for a draft made here
  never_sent: string
  not_known: string
  conflicts: string[]
  checks: { ok: boolean; words: string }[]
  warnings: string[]
}

export interface DescriptionItem extends Described {
  model: string
  model_id: string
  facts: string[]
  now: string
  signed: { text: string; role: string; at: string; guess: boolean; written: boolean; why: string } | null
  drafted: DescriptionDraft | null
  rejected: { when: string; reason: string } | null
  place: string
  next: string
  was: string                  // the mark of the draft, sent back with whatever is done with it
  change: string               // why this person can't change or reject its draft, or ''
  sign: string                 // why they can't sign it, or ''
  roles: string[]              // the ones to choose from, when they could sign in several
  ask: boolean                 // whether AI can be asked for a draft of it
  write: boolean               // whether somebody can write one themselves
  change_by_ai: boolean        // whether AI can be asked for another wording of its draft
  proves: boolean
  off: string                  // why nothing can be done with it here
  cant: string[]
  only_yours: string
  no_models: string
}

/** One description as it is, and as it would be signed. look: what else needs a closer look. */
export interface Text { id: string; name: string; table: string; kind: string; now: string; after: string; guess: boolean; edited: boolean; written: boolean; look: string[]; was: string }
/** What could be signed with one sign-in. look: only when ticked by name. */
export interface Texts { model: string; model_id: string; ready: Text[]; look: Text[]; left_out: { id: string; name: string; why: string }[]; cant: string; largest: number; roles: string[]; proves: boolean }
export interface TextsConfirm { token: string; minutes: number; items: Text[]; signer: { name: string; role: string }; proves: boolean }
/** What isn't as this person saw it. start, name, where and end make a sentence; short follows the name in a list. old: the wording they saw, called label. */
export interface ChangedText { id: string; name: string; where: string; start: string; end: string; short: string; label: string; old: string }
export interface TextsChanged { items: ChangedText[]; since: string; rest: string[]; last: string }
export interface TextsReview { problems: { field: string; item: string; words: string }[]; changed: TextsChanged | null; confirm: TextsConfirm | null }
export type TextsWritten = { result: 'signed'; count: number } | { result: 'changed'; review: TextsReview }
  | { result: 'old' | 'used' | 'not confirmed' | 'busy' | 'down' | 'refused' | 'not proved' | 'proof too old' | 'no trail' | 'clocks' }
export type TextsProving = { result: 'prove'; to: string; which: string } | Exclude<TextsWritten, { result: 'signed' }>
export interface TextsWaiting { state: State; claims: string[]; confirm: TextsConfirm | null; kept: { items: string[]; ticked: string[]; together: boolean; role: string } }
export type DraftChanged = { result: 'saved' | 'rejected'; item: DescriptionItem } | { result: 'changed'; words: string; item: DescriptionItem } | { result: 'not saved'; words: string }

/** What publishing would write, or undoing would put back. token: only when it can be done now, once, for exactly these items. */
export interface Publishable { id: string; name: string; table: string; kind: string; model: string; now: string; after: string }
export interface PublishLook {
  model: string
  token: string
  minutes: number
  items: Publishable[]
  left_out: { id: string; name: string; why: string }[]
  taken_out: number            // published before and taken out since. They wait until somebody asks for them
  cant: string                 // why this person can't
  stop: string                 // what is in the way now, for anybody
  details: string
  last: { at: string; count: number; why_not: string } | null      // the last one that wasn't undone
}
export type Published = { result: 'done' | 'in part'; count: number; of: number; holds: boolean } | { result: 'not done' | 'used' | 'old' | 'no trail'; words: string; details?: string }

/** A page of the audit trail. count and since: how many of the same were counted together, and since when. waiting: how many are still being counted. */
export interface TrailAnswer {
  items: { at: string; what: string; why: string; who: string; entry: string; count: number; since: string }[]
  total: number
  start: number
  most: number
  unreadable: number
  waiting: number
  kinds: { id: string; name: string }[]
}

export type Models = List<Model> & { scan: string; notes: string[] }

/** What went wrong, in words for a person. */
export class Problem extends Error {
  details: string
  gone: boolean
  why: string                  // a word for what the page itself explains
  name: string                 // who is signed in, for the no-access page only
  constructor(words: string, details = '', gone = false, why = '', name = '') {
    super(words)
    this.details = details
    this.gone = gone
    this.why = why
    this.name = name
  }
}

export function ask<Answer>(path: string, values: Record<string, string> = {}, signal?: AbortSignal): Promise<Answer> {
  const query = new URLSearchParams(values).toString()
  return answerTo<Answer>(query ? `${path}?${query}` : path, { signal }, signal)
}

/** Send what a person filled in or confirmed. It is never sent a second time by itself. */
export function send<Answer>(path: string, body: object): Promise<Answer> {
  return answerTo<Answer>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}

let signedOut: () => void = () => {}
/** Who is told that a request was refused because nobody is signed in any more. */
export const whenSignedOut = (tell: () => void) => { signedOut = tell }

let tellWaiting: (count: number) => void = () => {}
/** Who is told how many signed descriptions aren't in their model yet: the menu. */
export const whenWaiting = (tell: typeof tellWaiting) => { tellWaiting = tell }

async function answerTo<Answer>(path: string, how: RequestInit, signal?: AbortSignal): Promise<Answer> {
  let answer: Response
  try {
    answer = await fetch(path, how)
  } catch {
    signal?.throwIfAborted()
    throw new Problem("The app isn't answering. Check that it is still running in the window you started it from.")
  }
  const body = await answer.json().catch(() => null)
  if (answer.ok && typeof body?.to_publish === 'number') tellWaiting(body.to_publish)
  signal?.throwIfAborted() // the page asked for something newer while this was read: that is no error, and no answer either
  if (answer.status === 401) signedOut()
  if (!answer.ok || body === null) throw new Problem(body?.problem ?? 'The app gave an answer that can’t be read.', body?.details, answer.status === 404, body?.why, body?.name)
  return body as Answer
}

/** Cancelled by the page itself, because it asked for something newer. Never shown. */
export const isStopped = (e: unknown) => e instanceof DOMException && e.name === 'AbortError'
export const asProblem = (e: unknown) => (e instanceof Problem ? e : new Problem('Something went wrong on this page.'))

/** One request at a time: each call cancels the one before it and gives the signal for the next. The last one is cancelled when the screen goes. */
export function useNewest() {
  const newest = useRef<AbortController>(undefined)
  useEffect(() => () => newest.current?.abort(), [])
  return useCallback(() => {
    newest.current?.abort()
    newest.current = new AbortController()
    return newest.current.signal
  }, [])
}

let first = true
let hear: (found: Read) => void = () => {}
/** Who is told about every reading: the menu, which shows how many decisions there are. */
export const whenRead = (tell: typeof hear) => { hear = tell }

/** Ask about lineage. The first time after the app opens, or with again, it is worked out now; after that, every screen shows the same reading. */
export async function read<Answer extends Read>(path: string, values: Record<string, string> = {}, again = false, signal?: AbortSignal): Promise<Answer> {
  const answer = await ask<Answer>(path, again || first ? { ...values, again: 'true' } : values, signal)
  first = false
  hear(answer)
  return answer
}

/** One answer for a screen. It is kept with what it was asked for, so an answer about something else is gone the moment the screen asks for another.
 *  before: the last one, for what may stay up while the next is worked out (a heading, the choices), never results. */
export function useRead<Answer extends Read>(path: string, which = '') {
  const [found, setFound] = useState<{ about: string; answer?: Answer; problem?: Problem }>()
  const [before, setBefore] = useState<Answer>()
  const [again, setAgain] = useState(0)
  const done = useRef(0)
  const about = JSON.stringify([path, which, again])
  useEffect(() => {
    const stop = new AbortController()
    let mine = true // an answer that comes after the screen asked for another is never kept, however it ends
    read<Answer>(path, which ? { which } : {}, again !== done.current, stop.signal).then(
      (answer) => { if (!mine) return; done.current = again; setFound({ about, answer }); setBefore(answer) },
      (e) => { if (mine && !isStopped(e)) setFound({ about, problem: asProblem(e) }) })
    return () => { mine = false; stop.abort() }
  }, [path, which, again, about])
  const now = found?.about === about ? found : undefined
  return { answer: now?.answer, before, problem: now?.problem, readAgain: useCallback(() => setAgain((n) => n + 1), []) }
}
