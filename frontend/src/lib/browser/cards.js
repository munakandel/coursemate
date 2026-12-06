// Checking the model's cards before the student sees them. Port of backend/coursemate/llm/cards.py.
import { MAX_CARD_WORDS, MAX_CARDS } from './config.js'

const normalize = (label) => String(label).replace(/\s+/g, ' ').trim().toLowerCase()

export function resolveSource(cited, hits) {
  if (typeof cited === 'boolean') return null
  let index
  if (typeof cited === 'number' && Number.isInteger(cited)) index = cited
  else {
    const text = String(cited ?? '').trim()
    const m = text.match(/^\[?\s*(\d+)\s*\]?$/)
    if (m) index = parseInt(m[1], 10)
    else return hits.find((h) => normalize(h.source) === normalize(text)) || null
  }
  return index >= 1 && index <= hits.length ? hits[index - 1] : null
}

export const SOURCE_SEPARATOR = '; '

export function resolveSources(cited, hits) {
  const found = []
  for (const item of Array.isArray(cited) ? cited : [cited]) {
    const h = resolveSource(item, hits)
    if (h && !found.includes(h)) found.push(h)
  }
  return found
}

export function trimAnswer(text, maxWords = MAX_CARD_WORDS) {
  const words = String(text).split(/\s+/).filter(Boolean)
  if (words.length <= maxWords) return words.join(' ')
  const cut = words.slice(0, maxWords).join(' ')
  const end = Math.max(cut.lastIndexOf('. '), cut.lastIndexOf('! '), cut.lastIndexOf('? '), /[.!?]$/.test(cut) ? cut.length - 1 : -1)
  if (end >= cut.length * 0.4) return cut.slice(0, end + 1)
  return cut.replace(/[,;:]+$/, '') + '…'
}

const BARE_ANSWER = /^\W*(?:yes|no|true|false|correct|incorrect|\S+)\W*$/i
const CARD_STOPWORDS = new Set(['what', 'is', 'a', 'an', 'the', 'of', 'in', 'to', 'and', 'does', 'do', 'how',
  'which', 'why', 'are', 'for', 'on', 'by', 'with', 'it', 'its', 'be', 'can'])

export const cardKey = (front) => new Set((String(front).toLowerCase().match(/[a-z0-9*]+/g) || []).filter((w) => !CARD_STOPWORDS.has(w)))

export function isRepeat(text, others, threshold = 0.75) {
  const key = text instanceof Set ? text : cardKey(text)
  for (const other of others) {
    const ok = other instanceof Set ? other : cardKey(other)
    const union = new Set([...key, ...ok])
    let inter = 0; for (const w of key) if (ok.has(w)) inter++
    if (union.size && inter / union.size >= threshold) return true
  }
  return false
}
const subset = (a, b) => [...a].every((x) => b.has(x))

export function validate(data, hits, { requireFileCoverage = false, limit = null, avoid = [] } = {}) {
  limit = limit || MAX_CARDS
  const avoidKeys = avoid.map((a) => cardKey(typeof a === 'object' ? a.front : a))
  const backKeys = avoid.filter((a) => typeof a === 'object').map((a) => cardKey(a.back || '')).filter((k) => k.size >= 4)
  if (!data || typeof data !== 'object' || Array.isArray(data)) return null
  if (data.answerable === false) return { answerable: false }
  if (!Array.isArray(data.cards)) return null
  const cards = [], seenFronts = [], seenBacks = [...backKeys]
  for (const c of data.cards) {
    if (!c || typeof c !== 'object' || !c.front || !c.back) continue
    if (BARE_ANSWER.test(String(c.back))) continue
    const cited = resolveSources(c.sources ?? c.source, hits)
    if (!cited.length) continue
    const front = String(c.front).trim()
    const backKey = cardKey(c.back)
    if (isRepeat(front, seenFronts) || isRepeat(front, avoidKeys) || (backKey.size >= 4 && isRepeat(backKey, seenBacks))) continue
    if (backKey.size && subset(backKey, cardKey(front))) continue
    seenFronts.push(cardKey(front)); seenBacks.push(backKey)
    cards.push({ front, back: trimAnswer(c.back), source: cited.map((h) => h.source).join(SOURCE_SEPARATOR),
      sources: cited.map((h) => h.source), source_url: null, file_ids: new Set(cited.map((h) => h.file_id)) })
  }
  if (!cards.length) return null
  let out = cards
  const required = new Set(hits.map((h) => h.file_id).filter(Boolean))
  if (requireFileCoverage && required.size <= limit) {
    const covered = new Set(cards.flatMap((c) => [...c.file_ids]))
    if (![...required].every((f) => covered.has(f))) return null
    out = keepEveryFile(cards, required, limit)
  }
  out = out.slice(0, limit)
  for (const c of out) delete c.file_ids
  return { answerable: true, cards: out }
}

function keepEveryFile(cards, fileIds, limit) {
  const first = new Map()
  cards.forEach((c, i) => { for (const f of c.file_ids) if (fileIds.has(f) && !first.has(f)) first.set(f, i) })
  const keep = new Set(first.values())
  for (let i = 0; i < cards.length && keep.size < limit; i++) keep.add(i)
  return cards.filter((_, i) => keep.has(i))
}
