// All calls to the backend live here. Formats follow docs/API_CONTRACT.md.
//
// Mock mode lets the UI work before the backend exists:
//   create a file frontend/.env.local containing   VITE_USE_MOCK=true
// and restart `npm run dev`.
import mockAnswer from '../mock/ask_answerable.json'
import mockRefusal from '../mock/ask_refusal.json'
import mockFiles from '../mock/files.json'

const BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000'
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true'

const wait = (ms) => new Promise((r) => setTimeout(r, ms))
const newId = () => 'c_' + Math.random().toString(36).slice(2, 10)

async function request(path, options = {}) {
  let res
  try {
    res = await fetch(BASE + path, options)
  } catch {
    throw new Error('Cannot reach the backend. Is `uvicorn main:app --reload` running?')
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || data.detail || `Request failed (${res.status})`)
  return data
}

// Link that opens a card's source file. PDFs jump to the page, e.g. "...#page=21".
export function sourceUrl(card) {
  if (!card.file_id || card.sourceDeleted || USE_MOCK) return null
  const page = /page (\d+)/.exec(card.source || '')
  return `${BASE}/files/${card.file_id}/content` + (page ? `#page=${page[1]}` : '')
}

export async function getFiles() {
  if (USE_MOCK) return structuredClone(mockFiles)
  return request('/files')
}

export async function uploadFile(file) {
  if (USE_MOCK) {
    await wait(800)
    return { file_id: 'f_' + Math.random().toString(36).slice(2, 6), filename: file.name, status: 'ready', chunks: 12 }
  }
  const form = new FormData()
  form.append('file', file)
  return request('/upload', { method: 'POST', body: form })
}

export async function deleteFile(fileId) {
  if (USE_MOCK) return { deleted: fileId }
  return request(`/files/${fileId}`, { method: 'DELETE' })
}

// exclude = cards the user already has for this question ("title: content"), for "More cards"
export async function askQuestion(question, exclude = []) {
  if (USE_MOCK) {
    await wait(1000)
    const known = /a\*|search|heuristic/i.test(question)
    if (!known) return { ...mockRefusal, question }
    return { ...mockAnswer, question, cards: mockAnswer.cards.map((c) => ({ ...c, id: newId() })) }
  }
  return request('/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  })
}
