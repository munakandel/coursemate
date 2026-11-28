// All backend calls live here.
const BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000'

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
const del = { method: 'DELETE' }

// The backend links uploaded files as "/files/…"; other links (webpages) are full URLs.
export const fileLink = (url) => (url && url.startsWith('/') ? BASE + url : url)

// Library
export const getFiles = () => request('/files')
export const deleteFile = (fileId) => request(`/files/${fileId}`, del)
export function uploadFile(file, conversationId) {
  const form = new FormData()
  form.append('file', file)
  form.append('conversation_id', conversationId)
  return request('/upload', { method: 'POST', body: form })
}
export const addWebpage = (url, conversationId) =>
  request('/webpages', json('POST', { url, conversation_id: conversationId }))
export const importGoogleFile = (conversationId, fileId, accessToken) =>
  request('/google/import', json('POST', { conversation_id: conversationId, file_id: fileId, access_token: accessToken }))
export const getGoogleStatus = () => request('/google/status')

// Conversations
export const getConversations = () => request('/conversations')
export const getConversation = (id) => request(`/conversations/${id}`)
export const createConversation = () => request('/conversations', json('POST', { title: 'New conversation' }))
export const deleteConversation = (id) => request(`/conversations/${id}`, del)
export const attachFile = (id, fileId) => request(`/conversations/${id}/files/${fileId}`, { method: 'PUT' })
export const detachFile = (id, fileId) => request(`/conversations/${id}/files/${fileId}`, del)
export const askQuestion = (question, conversationId) =>
  request('/ask', json('POST', { question, conversation_id: conversationId }))

// Flashcards
export const updateCard = (id, status) => request(`/flashcards/${id}`, json('PATCH', { status }))
export const removeCard = (id) => request(`/flashcards/${id}`, del)
export const clearConversationCards = (conversationId) =>
  request(`/conversations/${conversationId}/flashcards`, del)

// Models
export const getModels = () => request('/models')
export const selectModel = (name) => request('/models/selected', json('PUT', { name }))
