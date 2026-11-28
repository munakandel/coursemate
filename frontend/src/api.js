// All backend calls live here. Mock mode remains useful for visual frontend work.
import mockAnswer from '../mock/ask_answerable.json'
import mockRefusal from '../mock/ask_refusal.json'
import mockFiles from '../mock/files.json'

const BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000'
// The OAuth popup is served by the backend; only trust messages from there.
export const API_ORIGIN = new URL(BASE).origin
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true'
const mockConversation = {
  id: 'conv_mock', title: 'Mock conversation',
  attached_file_ids: mockFiles.files.map((f) => f.file_id), messages: [], cards: [],
}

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

const json = (method, body) => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})

export async function getFiles() {
  if (USE_MOCK) return structuredClone(mockFiles)
  return request('/files')
}

export async function uploadFile(file, conversationId) {
  if (USE_MOCK) return { file_id: 'f_mock', filename: file.name, status: 'ready', chunks: 12 }
  const form = new FormData()
  form.append('file', file)
  form.append('conversation_id', conversationId)
  return request('/upload', { method: 'POST', body: form })
}

export async function addWebpage(url, conversationId) {
  if (USE_MOCK) {
    return { file_id: 'f_web_mock', filename: 'Mock webpage', status: 'ready', chunks: 4,
      origin: 'web', external_id: url }
  }
  return request('/webpages', json('POST', { url, conversation_id: conversationId }))
}

export async function deleteFile(fileId) {
  if (USE_MOCK) return { deleted: fileId }
  return request(`/files/${fileId}`, { method: 'DELETE' })
}

export async function getConversations() {
  if (USE_MOCK) return { conversations: [structuredClone(mockConversation)] }
  return request('/conversations')
}

export async function createConversation() {
  if (USE_MOCK) return structuredClone(mockConversation)
  return request('/conversations', json('POST', { title: 'New conversation' }))
}

export async function getConversation(id) {
  if (USE_MOCK) return structuredClone(mockConversation)
  return request(`/conversations/${id}`)
}

export async function updateConversation(id, changes) {
  if (USE_MOCK) return { ...mockConversation, ...changes }
  return request(`/conversations/${id}`, json('PATCH', changes))
}

export async function setConversationFiles(id, fileIds) {
  if (USE_MOCK) return { attached_file_ids: fileIds }
  return request(`/conversations/${id}/files`, json('PUT', { file_ids: fileIds }))
}

export async function askQuestion(question, conversationId) {
  if (USE_MOCK) {
    const known = /a\*|search|heuristic/i.test(question)
    if (!known) return { ...mockRefusal, question }
    return {
      answerable: true, question, message: 'Created mock flashcards.',
      cards: mockAnswer.cards.map((card, i) => ({
        id: `c_mock_${i}`, front: card.front, back: card.back,
        source: card.source, source_url: null, status: 'unread',
      })),
    }
  }
  return request('/ask', json('POST', { question, conversation_id: conversationId }))
}

export async function updateCard(id, status) {
  if (USE_MOCK) return { id, status }
  return request(`/flashcards/${id}`, json('PATCH', { status }))
}

export async function removeCard(id) {
  if (USE_MOCK) return { id, status: 'removed' }
  return request(`/flashcards/${id}`, { method: 'DELETE' })
}

export async function deleteConversation(id) {
  if (USE_MOCK) return { deleted: id }
  return request(`/conversations/${id}`, { method: 'DELETE' })
}

export async function clearConversationCards(conversationId) {
  if (USE_MOCK) return { deleted: 0 }
  return request(`/conversations/${conversationId}/flashcards`, { method: 'DELETE' })
}

const MOCK_MODELS = {
  ollama_running: true, selected: 'llama3.2:3b', default: 'llama3.2:3b',
  models: [
    { name: 'qwen2.5:7b', label: 'Qwen 2.5 7B', tier: 'Best quality', speed: 'slow', ram_gb: 8,
      recommended: true, installed: false, pull: 'ollama pull qwen2.5:7b', best_for: 'Most reliable cards.' },
    { name: 'llama3.2:3b', label: 'Llama 3.2 3B', tier: 'Balanced', speed: 'medium', ram_gb: 4,
      installed: true, size_gb: 2, best_for: 'Good everyday default on a laptop.' },
  ],
}

export async function getModels() {
  if (USE_MOCK) return structuredClone(MOCK_MODELS)
  return request('/models')
}

export async function selectModel(name) {
  if (USE_MOCK) return { selected: name }
  return request('/models/selected', json('PUT', { name }))
}

export async function getGoogleStatus() {
  if (USE_MOCK) return { configured: false, connected: false }
  return request('/google/status')
}

export async function connectGoogle() {
  return request('/google/connect')
}

export async function getGoogleFiles(query = '') {
  return request(`/google/files?q=${encodeURIComponent(query)}`)
}

export async function importGoogleFile(conversationId, fileId) {
  return request('/google/import', json('POST', { conversation_id: conversationId, file_id: fileId }))
}
