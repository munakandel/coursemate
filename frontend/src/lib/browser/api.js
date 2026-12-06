// The online demo's "backend": the same functions as src/lib/api.js, answered inside the
// browser. Files, chats and cards are saved in this browser only; nothing is uploaded.
// vite.config.js swaps this file in for src/lib/api.js when COURSEMATE_BROWSER=1.
import { DEFAULT_MODEL, DEMO_ATTACH, EXPLAIN_FIRST, CHECK_SUPPORT, HISTORY_QUESTIONS, MAX_REQUESTED_CARDS,
  MAX_UPLOAD_MB, MODELS, TOP_K, WHOLE_FILE_CONTEXT, BROAD_CHUNKS_PER_FILE, BROAD_MAX_CHUNKS, ALLOWED_EXTENSIONS } from './config.js'
import * as store from './store.js'
import { parse } from './understand.js'
import { makeChunks } from './ingest.js'
import { embed } from './embed.js'
import { expandToFiles, focus, isRelevant, representativeChunks, search } from './retriever.js'
import { checkSupport, explain, GenerationError, generateCards, needsRewrite, renderCitations, standaloneQuestion } from './generator.js'
import { progress } from './progress.js'

const uid = (prefix) => prefix + '_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4)
const now = () => new Date().toISOString()
const fail = (message) => { throw new Error(message) }

// ---------------------------------------------------------------- state
let S = null                     // { files, conversations, messages, cards, settings }
const chunkCache = new Map()     // file_id -> chunks with Float32Array embeddings
let ready = null
let saveTimer = null
const save = () => { clearTimeout(saveTimer); saveTimer = setTimeout(() => store.set('state', S), 50) }

async function loadChunks(fileId) {
  if (!chunkCache.has(fileId)) chunkCache.set(fileId, (await store.get('chunks:' + fileId)) || [])
  return chunkCache.get(fileId)
}
async function chunksFor(fileIds) { return (await Promise.all(fileIds.map(loadChunks))).flat() }

const WELCOME = 'Hi! This is the online demo of CourseMate. Everything runs in your browser: your files, ' +
  'chats and cards stay on this computer, and the language model runs on your graphics chip (it downloads once, ' +
  'about 1.7 GB, then it’s saved).\nThree sample AI lectures are attached to this chat. Try:\n' +
  '• “What is A* search?”\n• “Make 5 flashcards about breadth-first search”\n• “Generate flashcards for these files”\n' +
  'Or add your own PDF or PPTX in the Library.'

async function seedDemo() {
  try {
    const res = await fetch(import.meta.env.BASE_URL + 'demo/index.json')
    if (!res.ok) return
    const demo = await res.json()
    for (const f of demo.files) {
      const fileId = uid('f')
      const chunks = f.chunks.map((c, i) => ({ ...c, id: `${fileId}_${i}`, file_id: fileId, embedding: Float32Array.from(c.embedding) }))
      await store.set('chunks:' + fileId, chunks)
      chunkCache.set(fileId, chunks)
      S.files.push({ file_id: fileId, filename: f.filename, status: 'ready', chunks: chunks.length, origin: 'demo', created_at: now() })
    }
  } catch (e) { console.warn('Demo lectures not loaded', e) }
}

function init() {
  if (ready) return ready
  ready = (async () => {
    S = await store.get('state')
    if (!S) {
      S = { files: [], conversations: [], messages: [], cards: [], settings: { model: DEFAULT_MODEL, seeded: false } }
      progress.say('Preparing the sample lectures…')
      await seedDemo()
      progress.done()
      await store.set('state', S)
    }
  })()
  return ready
}
const api = (fn) => async (...args) => { await init(); return fn(...args) }

// ---------------------------------------------------------------- library
export const getFiles = api(async () => ({ files: S.files }))

export const deleteFile = api(async (fileId) => {
  S.files = S.files.filter((f) => f.file_id !== fileId)
  for (const c of S.conversations) c.attached_file_ids = c.attached_file_ids.filter((id) => id !== fileId)
  for (const card of S.cards) if (card.file_ids?.includes(fileId)) card.source_url = null
  chunkCache.delete(fileId)
  await store.del('chunks:' + fileId)
  save()
  return { deleted: fileId }
})

export const uploadFile = api(async (file, conversationId) => {
  const conv = S.conversations.find((c) => c.id === conversationId) || fail('That conversation no longer exists.')
  const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
  if (!ALLOWED_EXTENSIONS.includes(ext)) fail('Only PDF and PPTX files are supported.')
  if (file.size > MAX_UPLOAD_MB * 1e6) fail(`Files can be at most ${MAX_UPLOAD_MB} MB.`)
  const same = S.files.find((f) => f.filename === file.name && f.size === file.size)
  if (same) {
    if (!conv.attached_file_ids.includes(same.file_id)) conv.attached_file_ids.push(same.file_id)
    save()
    return { ...same, already_in_library: true }
  }
  const chunks = await makeChunks(file)
  if (!chunks.length) fail(`No text could be read from ${file.name}. Scanned PDFs (pictures of text) aren’t supported.`)
  const vectors = await embed(chunks.map((c) => c.text))
  const fileId = uid('f')
  const stored = chunks.map((c, i) => ({ ...c, id: `${fileId}_${i}`, file_id: fileId, embedding: vectors[i] }))
  await store.set('chunks:' + fileId, stored)
  chunkCache.set(fileId, stored)
  const record = { file_id: fileId, filename: file.name, status: 'ready', chunks: stored.length, size: file.size, origin: 'upload', created_at: now() }
  S.files.push(record)
  conv.attached_file_ids.push(fileId)
  save()
  return record
})

export const addWebpage = api(async () => fail('Webpages can’t be added in the online demo: browsers don’t let one site read another. ' +
  'Save the page as a PDF (Print, then Save as PDF) and upload that instead.'))
export const importGoogleFile = api(async () => fail('Google Drive import needs the local version of CourseMate.'))
export const getGoogleStatus = api(async () => ({ configured: false, missing: ['the local version of CourseMate (Drive import isn’t available in the online demo)'] }))

// ---------------------------------------------------------------- conversations
const summary = (c) => ({ id: c.id, title: c.title, created_at: c.created_at, updated_at: c.updated_at,
  message_count: S.messages.filter((m) => m.conversation_id === c.id).length,
  card_count: S.cards.filter((x) => x.conversation_id === c.id && x.status !== 'removed').length })
const publicCard = ({ conversation_id, file_ids, sources, ...card }) => card

export const getConversations = api(async () => ({
  conversations: [...S.conversations].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).map(summary),
}))

export const getConversation = api(async (id) => {
  const c = S.conversations.find((x) => x.id === id) || fail('That conversation no longer exists.')
  return { ...summary(c), attached_file_ids: [...c.attached_file_ids],
    messages: S.messages.filter((m) => m.conversation_id === id).map(({ id: mid, role, content, kind }) => ({ id: mid, role, text: content, kind })),
    cards: S.cards.filter((x) => x.conversation_id === id && x.status !== 'removed').map(publicCard) }
})

export const createConversation = api(async () => {
  const c = { id: uid('conv'), title: 'New conversation', attached_file_ids: [], created_at: now(), updated_at: now() }
  if (!S.settings.seeded) {                      // the very first chat: sample lectures and a welcome
    S.settings.seeded = true
    c.attached_file_ids = S.files.filter((f) => DEMO_ATTACH.includes(f.filename)).map((f) => f.file_id)
    if (c.attached_file_ids.length) S.messages.push({ id: uid('msg'), conversation_id: c.id, role: 'assistant', content: WELCOME, kind: 'help', created_at: now() })
  }
  S.conversations.push(c)
  save()
  return { id: c.id, title: c.title }
})

export const deleteConversation = api(async (id) => {
  S.conversations = S.conversations.filter((c) => c.id !== id)
  S.messages = S.messages.filter((m) => m.conversation_id !== id)
  S.cards = S.cards.filter((c) => c.conversation_id !== id)
  save()
  return { deleted: id }
})

export const attachFile = api(async (id, fileId) => {
  const c = S.conversations.find((x) => x.id === id) || fail('That conversation no longer exists.')
  if (!c.attached_file_ids.includes(fileId)) c.attached_file_ids.push(fileId)
  save(); return { attached_file_ids: c.attached_file_ids }
})
export const detachFile = api(async (id, fileId) => {
  const c = S.conversations.find((x) => x.id === id) || fail('That conversation no longer exists.')
  c.attached_file_ids = c.attached_file_ids.filter((f) => f !== fileId)
  save(); return { attached_file_ids: c.attached_file_ids }
})

// ---------------------------------------------------------------- flashcards
export const updateCard = api(async (id, status) => {
  const card = S.cards.find((c) => c.id === id) || fail('That card no longer exists.')
  card.status = status; save(); return publicCard(card)
})
export const removeCard = api(async (id) => {
  const card = S.cards.find((c) => c.id === id) || fail('That card no longer exists.')
  card.status = 'removed'; save(); return { removed: id }
})
export const clearConversationCards = api(async (id) => {
  S.cards = S.cards.filter((c) => c.conversation_id !== id); save(); return { cleared: id }
})

// ---------------------------------------------------------------- models
export const getModels = api(async () => ({
  ollama_running: true, selected: S.settings.model, default: DEFAULT_MODEL,
  models: MODELS.map((m) => ({ ...m, installed: true, broken: false, pull: null })),
}))
export const selectModel = api(async (name) => {
  if (!MODELS.some((m) => m.name === name)) fail('That model isn’t available in the online demo.')
  S.settings.model = name; save(); return { selected: name }
})

// ---------------------------------------------------------------- ask (services/pipeline.py)
const quote = (text, limit = 80) => { text = text.split(/\s+/).join(' '); return `“${text.slice(0, limit)}${text.length > limit ? '…' : ''}”` }

function helpMessage(names) {
  const sources = names.length ? `Sources in this chat: ${names.join(', ')}.`
    : 'This chat has no sources yet: upload a PDF or PPTX in the Library.'
  return 'I turn your sources into flashcards. Try:\n• a question: “What is A* search?”\n' +
    '• a topic and a number: “Make 5 flashcards about heuristics”\n• everything attached: “Generate flashcards for these files”\n' +
    '• a follow-up: “Is it optimal?” or “Give me 3 more”\n' + sources
}
function notFound(query, names) {
  if (!names.length) return 'This chat has no sources yet. Upload a PDF or PPTX in the Library, then ask again.'
  return `I couldn't find anything about ${quote(query)} in ${names.join(', ')}. Try other words, or add a source that covers it.`
}
function successMessage(request, label, cards, withSources = true) {
  const made = cards.length
  let text = `Created ${made} flashcard${made !== 1 ? 's' : ''}`
  if (request.kind === 'topic_set') text += ` about ${quote(label)}`
  else if (request.kind === 'file_set') text += ' from the attached files'
  if (request.count && made < request.count) text += ` (you asked for ${request.count}; the sources only supported ${made} distinct ones)`
  if (request.clamped_from) text += ` (I make at most ${MAX_REQUESTED_CARDS} at a time)`
  if (!withSources) return text + '.'
  return text + '. Sources: ' + [...new Set(cards.flatMap((c) => c.sources))].sort().join('; ')
}
function previousTopic(history) {
  for (const t of [...history].reverse()) { const r = parse(t); if ((r.kind === 'question' || r.kind === 'topic_set') && r.topic) return r.topic }
  return ''
}

async function retrieve(request, query, fileIds) {
  const chunks = await chunksFor(fileIds)
  const n = request.count || 0
  if (request.kind === 'file_set') {
    const perFile = Math.max(BROAD_CHUNKS_PER_FILE, Math.ceil(n / Math.max(fileIds.length, 1)) + 1)
    const hits = representativeChunks(fileIds, chunks, perFile, Math.max(BROAD_MAX_CHUNKS, n + 4))
    const good = hits.filter((h) => !h.low_value)
    return good.length ? good : hits
  }
  const k = Math.max(TOP_K, n + 3)
  const pool = await search(query, chunks, request.kind === 'topic_set' ? 2 * k : k)
  if (!isRelevant(pool)) return []
  let hits = pool.filter((h) => !h.low_value)
  if (request.kind === 'topic_set') hits = focus(hits, query, k).slice(0, k)
  else if (WHOLE_FILE_CONTEXT) hits = expandToFiles(hits, chunks)
  return hits
}

export const askQuestion = api(async (rawQuestion, conversationId) => {
  const conv = S.conversations.find((c) => c.id === conversationId) || fail('That conversation no longer exists.')
  const question = rawQuestion.trim()
  const addMessage = (role, content, kind = null, id = uid('msg')) => {
    S.messages.push({ id, conversation_id: conversationId, role, content, kind, created_at: now() })
    conv.updated_at = now(); save(); return id
  }
  const reply = (text, kind, extra = {}) => { addMessage('assistant', text, kind)
    return { answerable: false, kind, question, message: text, conversation_id: conversationId, ...extra } }
  if (!question) return { answerable: false, kind: 'help', question, message: 'Type a question or a request such as “make 5 flashcards about X”.', conversation_id: conversationId }

  const history = S.messages.filter((m) => m.conversation_id === conversationId && m.role === 'user').slice(-20).map((m) => m.content).slice(-HISTORY_QUESTIONS)
  addMessage('user', question)
  if (conv.title === 'New conversation') conv.title = question.slice(0, 60)
  const fileIds = conv.attached_file_ids.filter((id) => S.files.some((f) => f.file_id === id))
  const names = S.files.filter((f) => fileIds.includes(f.file_id)).map((f) => f.filename)

  let request = parse(question)
  if (request.more && request.kind === 'file_set') {
    const topic = previousTopic(history)
    if (topic) request = { ...request, kind: 'topic_set', topic }
  }
  if (request.kind === 'help') return reply(helpMessage(names), 'help')

  const model = S.settings.model
  try {
    const followUp = request.kind !== 'file_set' && needsRewrite(request.topic, history, request.kind === 'question')
    const query = followUp ? await standaloneQuestion(request.topic, history, request.kind === 'question', model) : request.topic
    progress.say('Searching your sources…')
    const hits = await retrieve(request, query, fileIds)
    progress.done()
    if (!hits.length) return reply(notFound(query, names), 'refusal', { search_query: query })

    const avoid = S.cards.filter((c) => c.conversation_id === conversationId).map((c) => ({ front: c.front, back: c.back }))
    let explanation = null
    if (request.kind === 'question' && EXPLAIN_FIRST) {
      explanation = await explain(query, hits, model)
      if (explanation === null) return reply(notFound(query, names), 'refusal', { search_query: query })
    }
    let result = await generateCards(request.kind === 'question' ? query : question, hits, {
      history: followUp ? history : null, mode: request.kind, count: request.count, avoid,
      topic: request.kind === 'topic_set' ? query : '', model, explanation: explanation || '' })
    if (result.answerable && CHECK_SUPPORT) {
      const [kept, exp] = await checkSupport(result.cards, hits, explanation, model)
      result = kept.length ? { ...result, cards: kept } : { answerable: false }
      explanation = exp
    }
    if (!result.answerable) return reply(notFound(query, names), 'refusal', { search_query: query })

    const label = { topic_set: query, file_set: 'All attached files' }[request.kind] || question
    let text = successMessage(request, label, result.cards)
    const [body, sources] = renderCitations(explanation || '', hits)
    if (sources.length) {
      text = `${body}\n\n${sources.map((s, i) => `[${i + 1}] ${s}`).join('\n')}\n\n` + successMessage(request, label, result.cards, false)
    }
    const messageId = addMessage('assistant', text, 'success')
    const cards = result.cards.map((c) => ({ id: uid('c'), conversation_id: conversationId, front: c.front, back: c.back,
      source: c.source, sources: c.sources, source_url: null, status: 'unread', message_id: messageId, label,
      file_ids: [...new Set(hits.filter((h) => c.sources.includes(h.source)).map((h) => h.file_id))] }))
    S.cards.push(...cards); save()
    return { answerable: true, kind: 'success', question, search_query: query, request: request.kind, requested: request.count,
      label, cards: cards.map(publicCard), message: text, conversation_id: conversationId, model }
  } catch (e) {
    progress.done()
    const message = e instanceof GenerationError ? e.message : `Something went wrong: ${e.message || e}`
    addMessage('assistant', message, 'error')
    throw new Error(message)
  }
})
