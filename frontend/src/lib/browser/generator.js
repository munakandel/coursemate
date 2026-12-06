// Prompts and the card-writing loop. Port of backend/coursemate/llm/generator.py
// (Ollama calls replaced by the in-browser model in llm.js).
import { EXPLANATION_WORDS, MAX_CARD_WORDS, MAX_CARDS, MIN_CARDS, TOP_UP_ROUNDS } from './config.js'
import { validate } from './cards.js'
import { chat, GenerationError } from './llm.js'

export { GenerationError }

const MATERIAL = (context) => `Course material, as numbered context blocks:

${context}

---
`

const PROMPT = ({ context, task, count_rule, max_w, coverage_rule, history, explanation, request }) => MATERIAL(context) +
`You are a teaching assistant creating real question-and-answer flashcards
from the course material above.
${task}

Rules:
- If the context does not contain information for this, return exactly: {"answerable": false}
- ${count_rule}
- Each card tests ONE fact, and every card tests a DIFFERENT fact. Never repeat a question.
- When the request compares or connects ideas, a card may state how they relate, using the
  blocks for each idea.
- "front" is a standalone study question ending with "?"; "back" is its answer.
- Each answer is at most ${max_w} words and is a complete sentence.
- Each card's "sources" lists the NUMBER of every context block it uses, e.g. [2] or [1, 3].
- Only state what the context actually says. Do not use outside knowledge. Do not invent sources.
- Never add numbers, formulas or complexities that are not written in the context.
${coverage_rule}
Return JSON only, in this format:
{"answerable": true, "cards": [{"front": "...?", "back": "...", "sources": [1]}]}
${history}${explanation}
${request}
`

const CARD_SCHEMA = {
  type: 'object',
  properties: {
    answerable: { type: 'boolean' },
    cards: { type: 'array', items: { type: 'object', properties: {
      front: { type: 'string' }, back: { type: 'string' },
      sources: { type: 'array', items: { type: 'integer' }, minItems: 1 } }, required: ['front', 'back', 'sources'] } },
  },
  required: ['answerable'],
}

const REWRITE_PROMPT = (history, question) => `Rewrite the student's latest question so it can be understood on its own,
without the earlier questions. Replace words like "it", "this" or "they" with what they
refer to. Keep it short. If it is already standalone, repeat it unchanged.
Return only the rewritten question.

Earlier questions:
${history}

Latest question: ${question}
Rewritten question:`

const EXPLAIN_PROMPT = (context, question) => MATERIAL(context) + `You are a teaching assistant helping a student understand their course.
Answer the student's question using ONLY the course material above.

Write a short explanation, at most ${EXPLANATION_WORDS} words, for someone studying this course:
- Explain in your own plain sentences; do not just copy lines. Define a term the first
  time you use it.
- Connect ideas that appear in different blocks or lectures, and keep any conditions or
  exceptions the context gives.
- Only state what the context says. You may rephrase and combine it, but do not add
  facts, numbers or formulas it does not contain, and do not use outside knowledge.
- End each sentence with the numbers of the blocks it relies on, like [2] or [1, 4].
If the context does not cover the question, reply exactly: NOT_IN_CONTEXT

Question: ${question}
Explanation:`

const CHECK_PROMPT = (items) => `You are checking study material against the course text it cites.
For each item below, decide whether it is SUPPORTED by its source text:
- Supported: every claim in it is stated in the source text, or is a faithful rephrasing.
- Not supported: it adds a claim the source text does not make, changes a condition or
  exception, applies a statement to something the source says it about something else,
  or contradicts the source.
Judge only against the source text shown with each item, not your own knowledge.

${items}

Return JSON only: {"verdicts": [{"item": 1, "supported": true}, ...]} with one verdict per item.`

const CHECK_SCHEMA = {
  type: 'object',
  properties: { verdicts: { type: 'array', items: { type: 'object',
    properties: { item: { type: 'integer' }, supported: { type: 'boolean' } }, required: ['item', 'supported'] } } },
  required: ['verdicts'],
}

const NOT_IN_CONTEXT = 'NOT_IN_CONTEXT'
const CITATION = /\[(\d+(?:\s*,\s*\d+)*)\]/g
const FOLLOW_UP = /\b(it|its|they|them|their|this|that|these|those|he|she|his|her|the former|the latter|same|what about|how about|and what|tell me more|more detail|elaborate|explain more|another example|why is that)\b/i

export function needsRewrite(question, previous, shortIsFollowUp = true) {
  return previous.length > 0 && (FOLLOW_UP.test(question) || (shortIsFollowUp && question.split(/\s+/).filter(Boolean).length <= 3))
}

export async function standaloneQuestion(question, previous, shortIsFollowUp, model) {
  if (!needsRewrite(question, previous, shortIsFollowUp)) return question
  let text
  try {
    text = (await chat(REWRITE_PROMPT(previous.slice(-3).map((q) => `- ${q}`).join('\n'), question),
      { model, temperature: 0, maxTokens: 60 })).trim()
  } catch { return question }
  text = text ? text.split('\n')[0].trim().replace(/^"|"$/g, '').trim() : ''
  const n = text.split(/\s+/).filter(Boolean).length
  return n >= 2 && n <= 40 ? text : question
}

export const contextBlocks = (hits) => hits.map((h, i) => `[${i + 1}] (from ${h.source})\n${h.text}`).join('\n\n')

export async function explain(question, hits, model) {
  const text = (await chat(EXPLAIN_PROMPT(contextBlocks(hits), question), { model, maxTokens: 2 * EXPLANATION_WORDS + 100 })).trim()
  if (!text || text.slice(0, 40).toUpperCase().replace(/ /g, '_').includes(NOT_IN_CONTEXT)) return null
  return text
}

export function renderCitations(text, hits) {
  const order = []
  const body = text.replace(CITATION, (_, group) => {
    const nums = new Set()
    for (const part of group.split(',')) {
      const i = parseInt(part, 10)
      if (i >= 1 && i <= hits.length) {
        const source = hits[i - 1].source
        if (!order.includes(source)) order.push(source)
        nums.add(order.indexOf(source) + 1)
      }
    }
    return nums.size ? '[' + [...nums].sort((a, b) => a - b).join(', ') + ']' : ''
  }).replace(/[ \t]+([.,;:])/g, '$1')
  return [body.trim(), order]
}

export function parseJson(raw) {
  try { return JSON.parse(raw) } catch {
    const m = (raw || '').match(/\{[\s\S]*\}/)
    try { return m ? JSON.parse(m[0]) : null } catch { return null }
  }
}

export async function checkSupport(cards, hits, explanation, model) {
  const textOf = {}
  for (const h of hits) (textOf[h.source] ||= []).push(h.text)
  const items = cards.map((c) => [`Flashcard. Question: ${c.front}\nAnswer: ${c.back}`, c.sources])
  if (explanation) {
    const cited = new Set()
    for (const m of explanation.matchAll(CITATION)) for (const n of m[1].split(',')) {
      const i = parseInt(n, 10); if (i >= 1 && i <= hits.length) cited.add(hits[i - 1].source)
    }
    if (cited.size) items.push([`Explanation: ${explanation.replace(CITATION, '')}`, [...cited].sort()])
    else explanation = null
  }
  const blocks = items.map(([claim, sources], i) =>
    `Item ${i + 1}\n${claim}\nSource text:\n` + sources.map((s) => `(${s}) ` + (textOf[s] || []).join(' ')).join('\n'))
  let verdicts
  try {
    const data = parseJson(await chat(CHECK_PROMPT(blocks.join('\n\n')), { model, temperature: 0, schema: CHECK_SCHEMA }))
    verdicts = Object.fromEntries(data.verdicts.map((v) => [v.item, v.supported]))
  } catch { return [cards, explanation] }
  const kept = cards.filter((_, i) => verdicts[i + 1] ?? true)
  if (explanation && !(verdicts[items.length] ?? true)) explanation = null
  return [kept, explanation]
}

export function buildPrompt(question, hits, { history = null, mode = 'question', count = null, topic = '', explanation = '' } = {}) {
  let task, request
  if (mode === 'file_set') {
    task = 'Create a useful study set from the attached-file evidence above. The request ' +
      'is an instruction, so do not reject it for lacking a factual question.'
    request = `Request: ${question}`
  } else if (mode === 'topic_set') {
    task = `Create a study set about the topic "${topic}" using ONLY the evidence above. ` +
      'Use only evidence that is about this topic; ignore unrelated blocks.'
    request = `Topic: ${topic}`
  } else {
    task = "Answer the student's question using ONLY the evidence above."
    request = `Question: ${question}`
  }
  const count_rule = count ? `Create exactly ${count} flashcard${count !== 1 ? 's' : ''}.` : `Create ${MIN_CARDS} to ${MAX_CARDS} flashcards.`
  const coverage_rule = mode === 'file_set'
    ? '- You MUST include at least one card sourced from EACH filename represented in the evidence. A response that omits a represented file is invalid.\n' : ''
  const historyText = history && history.length
    ? '\nEarlier questions in this chat (only to understand words like "it"; not evidence):\n' + history.map((q) => `- ${q}`).join('\n') + '\n' : ''
  const explanationText = explanation
    ? '\nAn explanation of the answer, written from the context. Base the cards on it, but cite the context blocks:\n' + explanation + '\n' : ''
  return PROMPT({ context: contextBlocks(hits), task, count_rule, max_w: MAX_CARD_WORDS, coverage_rule,
    history: historyText, explanation: explanationText, request })
}

export async function generateCards(question, hits, { history = null, mode = 'question', count = null, avoid = [], topic = '', retries = 1, model, explanation = '' } = {}) {
  const limit = count || MAX_CARDS
  const attempt = async (n, evidence, exclude, coverage) => {
    const prompt = buildPrompt(question, evidence, { history, mode, count: n, topic, explanation: evidence === hits ? explanation : '' })
    return validate(parseJson(await chat(prompt, { model, schema: CARD_SCHEMA })), evidence,
      { requireFileCoverage: coverage, limit: n || limit, avoid: exclude })
  }
  let result = null
  for (let i = 0; i <= retries; i++) {
    result = await attempt(count, hits, avoid, mode === 'file_set')
    if (result !== null) break
  }
  if (!result || !result.answerable) return { answerable: false }
  let cards = result.cards
  for (let r = 0; r < (count ? TOP_UP_ROUNDS : 0); r++) {
    const missing = count - cards.length
    if (missing <= 0) break
    const cited = new Set(cards.flatMap((c) => c.sources))
    const fresh = hits.filter((h) => !cited.has(h.source))
    const extra = await attempt(missing, fresh.length ? fresh : hits, [...avoid, ...cards], false)
    if (!extra || !extra.answerable || !extra.cards.length) break
    cards = cards.concat(extra.cards)
  }
  return { answerable: true, cards: cards.slice(0, limit) }
}
