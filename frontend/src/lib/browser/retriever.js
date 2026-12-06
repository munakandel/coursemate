// Hybrid (vector + BM25) search over the chunks stored in the browser.
// Port of backend/coursemate/rag/retriever.py; embeddings come from embed.js.
import {
  BROAD_CHUNKS_PER_FILE, BROAD_MAX_CHUNKS, CONTEXT_MAX_FILES, CONTEXT_NEIGHBOURS, CONTEXT_WORD_BUDGET,
  DUPLICATE_CONTAINMENT, EMBED_QUERY_PREFIX, HYBRID_CANDIDATES, RELEVANCE_THRESHOLD, RRF_K, TOP_K, TOPIC_MARGIN,
} from './config.js'
import { embed } from './embed.js'
import { lowValue } from './ingest.js'

const TOKEN = /[a-z0-9]+(?:\*|\+\+|#)?/g
const STOPWORDS = new Set(`a an and are as at be by can do does for from has have how i in is it its
of on or that the their them then there these they this to was what when where which who
why will with you your about into than also more most such each other`.split(/\s+/))
const SUFFIXES = ['izations', 'ization', 'ational', 'fulness', 'iveness', 'ations', 'ation', 'ities',
  'ity', 'ings', 'ing', 'ies', 'ied', 'ers', 'er', 'ed', 'es', 'ly', 's', 'e']

export function stem(token) {
  if (!/^[a-z]+$/.test(token) || token.length <= 4) return token
  for (const s of SUFFIXES) if (token.endsWith(s) && token.length - s.length >= 4) return token.slice(0, -s.length)
  return token
}
export const tokenize = (text) => (text.toLowerCase().match(TOKEN) || []).filter((t) => !STOPWORDS.has(t)).map(stem)
const wordCount = (text) => text.split(/\s+/).filter(Boolean).length
const dot = (a, b) => { let s = 0; for (let i = 0; i < a.length; i++) s += a[i] * b[i]; return s }

// chunks: [{id, file_id, text, source, num, part, low_value, embedding: Float32Array}]
const hit = (c, similarity) => ({ id: c.id, text: c.text, source: c.source, source_url: null, file_id: c.file_id,
  num: c.num, low_value: !!c.low_value || lowValue(c.text), similarity })

function counter(tokens) { const m = new Map(); for (const t of tokens) m.set(t, (m.get(t) || 0) + 1); return m }
const lexCache = new WeakMap()
function lex(c) { let v = lexCache.get(c); if (!v) { const t = tokenize(c.text); v = { tf: counter(t), len: t.length }; lexCache.set(c, v) } return v }

export function bm25Search(question, chunks, n = HYBRID_CANDIDATES, k1 = 1.5, b = 0.75) {
  const terms = [...new Set(tokenize(question))]
  if (!terms.length || !chunks.length) return []
  const rows = chunks.map((c) => [c, lex(c)])
  const avg = rows.reduce((s, [, l]) => s + l.len, 0) / rows.length || 1
  const idf = {}
  for (const t of terms) {
    const df = rows.filter(([, l]) => l.tf.has(t)).length
    idf[t] = Math.log(1 + (rows.length - df + 0.5) / (df + 0.5))
  }
  const scored = []
  for (const [c, l] of rows) {
    let score = 0
    for (const t of terms) {
      const f = l.tf.get(t) || 0
      if (f) score += idf[t] * f * (k1 + 1) / (f + k1 * (1 - b + b * l.len / avg))
    }
    if (score > 0) scored.push([c, score])
  }
  return scored.sort((x, y) => y[1] - x[1]).slice(0, n)
}

export async function search(question, chunks, k = TOP_K) {
  if (!chunks.length) return []
  const [q] = await embed([EMBED_QUERY_PREFIX + question])
  const cos = (c) => Math.round(dot(c.embedding, q) * 1e4) / 1e4
  const vector = chunks.map((c) => [c, cos(c)]).sort((a, b) => b[1] - a[1]).slice(0, HYBRID_CANDIDATES)
  const keyword = bm25Search(question, chunks)
  const fused = new Map()
  vector.forEach(([c], rank) => fused.set(c.id, (fused.get(c.id) || 0) + 1 / (RRF_K + rank + 1)))
  keyword.forEach(([c], rank) => fused.set(c.id, (fused.get(c.id) || 0) + 1 / (RRF_K + rank + 1)))
  const byId = new Map(vector.map(([c, s]) => [c.id, hit(c, s)]))
  for (const [c] of keyword) if (!byId.has(c.id)) byId.set(c.id, hit(c, cos(c)))
  const order = [...fused].sort((a, b) => b[1] - a[1]).map(([id]) => byId.get(id))
  return diversify(order, k)
}

export function diversify(hits, k, minContainment = DUPLICATE_CONTAINMENT) {
  const kept = [], keptTokens = []
  for (const h of hits) {
    const tokens = new Set(tokenize(h.text))
    let merged = false
    for (let i = 0; i < keptTokens.length; i++) {
      const other = keptTokens[i]
      const smaller = Math.min(tokens.size, other.size)
      if (smaller < 5) continue
      let inter = 0; for (const t of tokens) if (other.has(t)) inter++
      if (inter / smaller >= minContainment) {
        if (tokens.size > other.size) {
          kept[i] = { ...h, similarity: Math.max(kept[i].similarity || 0, h.similarity || 0) }
          keptTokens[i] = tokens
        }
        merged = true
        break
      }
    }
    if (!merged) {
      if (kept.length === k) break
      kept.push(h); keptTokens.push(tokens)
    }
  }
  return kept
}

function commonTerms(hits, share = 0.8) {
  const counts = new Map()
  for (const h of hits) for (const t of new Set(tokenize(h.text))) counts.set(t, (counts.get(t) || 0) + 1)
  return new Set([...counts].filter(([, n]) => hits.length && n / hits.length >= share).map(([t]) => t))
}

export const bestSimilarity = (hits) => hits.reduce((m, h) => (h.similarity != null && h.similarity > m ? h.similarity : m), 0)
export const isRelevant = (hits) => bestSimilarity(hits) >= RELEVANCE_THRESHOLD

export function focus(hits, topic, want = 0, margin = TOPIC_MARGIN) {
  const common = commonTerms(hits)
  const terms = new Set(tokenize(topic).filter((t) => !common.has(t)))
  const best = bestSimilarity(hits)
  const tokens = hits.map((h) => new Set(tokenize(h.text)))
  const all = (t) => terms.size && [...terms].every((x) => t.has(x))
  const keep = hits.map((h, i) => (h.similarity || 0) >= best - margin || all(tokens[i]))
  const kept = () => keep.filter(Boolean).length
  if (terms.size && kept() < want) {
    const specific = [...terms].sort((a, b) => (tokens.filter((t) => t.has(a)).length - tokens.filter((t) => t.has(b)).length) || (b.length - a.length))[0]
    for (let i = 0; i < tokens.length && kept() < want; i++) if (!keep[i] && tokens[i].has(specific)) keep[i] = true
  }
  const out = hits.filter((_, i) => keep[i])
  return out.length ? out : hits
}

function fileSlides(fileId, chunks) {
  const rows = chunks.filter((c) => c.file_id === fileId).sort((a, b) => (a.num || 0) - (b.num || 0) || a.part - b.part)
  const hits = rows.map((c) => hit(c, null))
  return diversify(hits, hits.length).filter((c) => !c.low_value)
}

export function expandToFiles(hits, chunks, maxFiles = CONTEXT_MAX_FILES, budget = CONTEXT_WORD_BUDGET, neighbours = CONTEXT_NEIGHBOURS) {
  const files = [...new Set(hits.map((h) => h.file_id))].slice(0, maxFiles)
  const evidence = []
  let used = 0
  const add = (items) => { for (const it of items) { const w = wordCount(it.text); if (used + w > budget) continue; evidence.push(it); used += w } }
  for (const fileId of files) {
    const slides = fileSlides(fileId, chunks)
    if (!slides.length) continue
    if (used + slides.reduce((s, x) => s + wordCount(x.text), 0) <= budget) { add(slides); continue }
    const near = new Set()
    for (const h of hits) {
      if (h.file_id !== fileId || h.num == null) continue
      let best = 0
      slides.forEach((s, j) => { if (Math.abs((s.num || 0) - h.num) < Math.abs((slides[best].num || 0) - h.num)) best = j })
      for (let j = Math.max(0, best - neighbours); j < Math.min(slides.length, best + neighbours + 1); j++) near.add(j)
    }
    add([...near].sort((a, b) => a - b).map((j) => slides[j]))
  }
  add(hits.filter((h) => !files.includes(h.file_id)))
  return evidence.length ? evidence : hits
}

export function representativeChunks(fileIds, chunks, perFile = BROAD_CHUNKS_PER_FILE, maxChunks = BROAD_MAX_CHUNKS) {
  const byFile = []
  for (const fileId of fileIds) {
    let rows = chunks.filter((c) => c.file_id === fileId).sort((a, b) => (a.num || 0) - (b.num || 0) || a.source.localeCompare(b.source))
    if (!rows.length) continue
    rows = rows.filter((c) => !c.low_value).length ? rows.filter((c) => !c.low_value) : rows
    const count = Math.min(perFile, rows.length)
    const indices = Array.from({ length: count }, (_, i) => Math.min(rows.length - 1, Math.floor((i + 0.5) * rows.length / count)))
    const seen = new Set(), fileHits = []
    for (const i of indices) {
      if (seen.has(rows[i].source)) continue
      seen.add(rows[i].source); fileHits.push(hit(rows[i], null))
    }
    byFile.push(fileHits)
  }
  const out = []
  for (let i = 0; i < perFile; i++) for (const f of byFile) if (i < f.length) out.push(f[i])
  return out.slice(0, maxChunks)
}
