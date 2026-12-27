// The service's answers, and the one way to ask for them. What a status means and what may be done is decided there, never here.

export interface Session {
  practice: boolean
  banner: string
  reads_only: string
  signer: { name: string; role: string; problem: string }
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

export interface List<Item> {
  items: Item[]
  total: number
  next: number | null
  read: string
  read_at: string
}

export type Models = List<Model> & { scan: string; notes: string[] }

/** What went wrong, in words for a person. */
export class Problem extends Error {}

export async function ask<Answer>(path: string, values: Record<string, string> = {}, signal?: AbortSignal): Promise<Answer> {
  const query = new URLSearchParams(values).toString()
  let answer: Response
  try {
    answer = await fetch(query ? `${path}?${query}` : path, { signal })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new Problem("The app isn't answering. Check that it is still running in the window you started it from.")
  }
  const body = await answer.json().catch(() => null)
  if (!answer.ok || body === null) throw new Problem(body?.problem ?? 'The app gave an answer that can’t be read.')
  return body as Answer
}

export const isStopped = (e: unknown) => e instanceof DOMException && e.name === 'AbortError'
export const words = (e: unknown) => (e instanceof Problem ? e.message : 'Something went wrong on this page.')
