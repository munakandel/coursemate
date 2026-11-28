import { useEffect, useRef, useState } from 'react'
import {
  askQuestion, createConversation, deleteConversation, getConversation, getConversations,
} from '../lib/api'

const localId = () => Math.random().toString(36).slice(2)

// Conversations, the open chat, its messages, and asking questions.
// `detail` is the open chat as loaded from the server; the library and deck hooks
// take their attachments and cards from it.
export default function useChats() {
  const [conversations, setConversations] = useState([])
  const [activeId, setActiveId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [messages, setMessages] = useState([])
  const [pendingIds, setPendingIds] = useState([])   // chats with a question in flight

  // The chat on screen right now. Async work compares against it after awaiting, so a
  // slow response never lands in a chat the student switched away from.
  const activeRef = useRef(null)
  const isActive = (id) => activeRef.current === id
  // Selected but not loaded yet: its messages, cards and attachments aren't known.
  const opening = activeId !== null && detail?.id !== activeId

  const say = (role, text, kind, id = localId()) =>
    setMessages((items) => [...items, { id, role, text, kind }])
  const sayError = (error) => say('assistant', error.message, 'error')

  const refresh = async () => {
    const { conversations: list } = await getConversations()
    setConversations(list)
    return list
  }

  const open = async (id) => {
    if (id === activeRef.current && detail?.id === id) return     // already open
    activeRef.current = id
    setActiveId(id)
    // Nothing from the previous chat stays on screen (or clickable) while this one loads.
    setMessages([])
    setDetail(null)
    const loaded = await getConversation(id)
    if (!isActive(id)) return              // the student clicked another chat meanwhile
    setMessages(loaded.messages)
    setDetail(loaded)
  }

  const create = async () => {
    const conversation = await createConversation()
    await refresh()
    await open(conversation.id)
  }

  const remove = async (id) => {
    const conversation = conversations.find((item) => item.id === id)
    const name = conversation ? `“${conversation.title}”` : 'this chat'
    if (!window.confirm(`Delete ${name} with its messages and flashcards? Your files stay in the library.`)) return
    await deleteConversation(id)
    let list = await refresh()
    if (!list.length) {
      list = [await createConversation()]
      setConversations(list)
    }
    if (isActive(id)) await open(list[0].id)
  }

  // Returns the response if it still belongs to the open chat, otherwise null.
  const ask = async (question) => {
    const conversationId = activeRef.current
    if (!conversationId || opening) return null
    say('user', question)
    setPendingIds((ids) => [...ids, conversationId])
    try {
      const response = await askQuestion(question, conversationId)
      // The backend saved the reply either way; only paint it if it's still on screen.
      if (!isActive(conversationId)) return null
      // A success message carries its set's id, so clicking it opens that set.
      const setId = response.answerable ? response.cards[0].message_id : undefined
      say('assistant', response.message, response.kind || (response.answerable ? 'success' : 'refusal'), setId)
      return response
    } catch (error) {
      if (isActive(conversationId)) sayError(error)
      return null
    } finally {
      setPendingIds((ids) => ids.filter((id) => id !== conversationId))
      refresh().catch(() => {})
    }
  }

  useEffect(() => {
    getConversations()
      .then(async ({ conversations: list }) => {
        if (!list.length) list = [await createConversation()]
        setConversations(list)
        await open(list[0].id)
      })
      .catch(sayError)
  }, [])

  return {
    conversations, activeId, detail, messages, isActive, activeRef, say, sayError, refresh,
    open, create, remove, ask, opening, loading: pendingIds.includes(activeId),
  }
}
