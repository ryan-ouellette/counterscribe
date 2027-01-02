// Times are kept and sent in UTC. Every one is shown from here, and nowhere else: in the time zone of the person looking, or in the one the
// organization chose for everybody (display.time_zone). The browser's own list says when clocks change, so nothing here counts hours

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const LOCAL = 'local'
let zone: string | undefined                // undefined: this browser's own

/** Before the first screen, and the same for all of them. Says why when this browser can't do it: another zone would show the wrong hour. */
export function showIn(wanted: string): string {
  const to = wanted === LOCAL ? undefined : wanted
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: to })
  } catch {
    return `This browser doesn't know the time zone ${wanted}, which the settings choose (display.time_zone). Update the browser, or ask an administrator.`
  }
  zone = to
  return ''
}

/** The year, month and day on a wall calendar in that zone, as one number that sorts. */
function calendar(then: Date): { year: number; month: number; date: number } {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: zone, calendar: 'gregory', numberingSystem: 'latn', year: 'numeric', month: 'numeric', day: 'numeric' }).formatToParts(then)
  const of = (type: string) => Number(parts.find((p) => p.type === type)!.value)
  return { year: of('year'), month: of('month'), date: of('day') }
}
const inWords = (year: number, month: number, date: number) => `${date} ${MONTHS[month - 1]} ${year}`
const dayOf = (then: Date) => { const { year, month, date } = calendar(then); return inWords(year, month, date) }
const clock = (then: Date, named = false) => then.toLocaleTimeString([], { timeZone: zone, hour: 'numeric', minute: '2-digit', ...(named && { timeZoneName: 'short' }) })
const known = (at: string) => !Number.isNaN(new Date(at).getTime())
const UNKNOWN = "a day that isn't known"

/** 2027-03-26 as every screen writes it: 26 Mar 2027. A day by itself has no time zone. */
export function day(iso: string): string {
  const [year, month, date] = iso.split('-').map(Number)
  return inWords(year!, month!, date!)
}
/** 26 Mar 2027 at 5:48 PM, and the day alone. Nearly midnight, the day can be another one than in UTC. */
export const moment = (at: string) => (known(at) ? `${dayOf(new Date(at))} at ${clock(new Date(at))}` : UNKNOWN)
export const momentDay = (at: string) => (known(at) ? dayOf(new Date(at)) : UNKNOWN)
/** The same with the zone beside it, for what somebody may have to prove later: a signature, a decision, a line of the audit trail. */
export const momentInZone = (at: string) => (known(at) ? `${dayOf(new Date(at))} at ${clock(new Date(at), true)}` : UNKNOWN)
export function when(at: string): string {
  const then = new Date(at)
  return dayOf(then) === dayOf(new Date()) ? `Read today at ${clock(then)}` : `Read on ${moment(at)}`
}

/** How far the clocks there are ahead of UTC at that moment, in milliseconds. */
function ahead(then: number): number {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: zone, calendar: 'gregory', numberingSystem: 'latn', hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric' }).formatToParts(new Date(then))
  const of = (type: string) => Number(parts.find((p) => p.type === type)!.value)
  return Date.UTC(of('year'), of('month') - 1, of('day'), of('hour'), of('minute'), of('second')) - Math.floor(then / 1000) * 1000
}
const DAY = 86_400_000
/** When a day begins in the zone shown, or the day so many after it, in UTC as the service keeps its times. A day that isn't one goes as it is, and is refused. */
export function begins(date: string, after = 0): string {
  const midnight = Date.parse(`${date}T00:00:00Z`) + after * DAY
  if (Number.isNaN(midnight)) return date
  const then = new Date(midnight)
  const wanted = inWords(then.getUTCFullYear(), then.getUTCMonth() + 1, then.getUTCDate())
  // The clocks can change that day, and in a few places at midnight itself: the offset before and the one after are both tried, and the first moment of the day wins
  const tries = [ahead(midnight - DAY), ahead(midnight + DAY)].map((offset) => midnight - offset).sort((a, b) => a - b)
  const first = tries.find((t) => dayOf(new Date(t)) === wanted) ?? tries[1]!
  return `${new Date(first).toISOString().slice(0, -5)}+00:00`
}

const IN_WORDS = new RegExp(`\\b(\\d{1,2}) (${MONTHS.join('|')}) (\\d{4}) (\\d\\d):(\\d\\d) UTC\\b`, 'g')
/** The times inside a sentence of the app's own. Never for a text that somebody wrote: that is shown as it is. */
export const local = (words: string) => words.replace(IN_WORDS, (_, date, month, year, hour, minute) => moment(new Date(Date.UTC(+year, MONTHS.indexOf(month), +date, +hour, +minute)).toISOString()))
