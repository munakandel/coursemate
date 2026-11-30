import { useEffect, useState } from 'react'
import { clearConversationCards, removeCard, updateCard } from '../lib/api'

// The open chat's flashcards: sets, reviewed state, remove/undo and clearing.
// Every action remembers the chat it started in; once it has awaited the backend, it
// only touches the screen if that chat is still the one open.
export default function useDeck(chats) {
  const [cards, setCards] = useState([])
  const [focusId, setFocusId] = useState(null)
  const [activeSet, setActiveSet] = useState('all')  // 'all' or the message_id of one set
  const [removed, setRemoved] = useState(null)       // { card, index } for Undo

  useEffect(() => { setActiveSet('all'); setRemoved(null) }, [chats.activeId])
  // While a chat is opening (detail is null) the previous chat's cards are cleared.
  useEffect(() => { setCards(chats.detail ? chats.detail.cards : []) }, [chats.detail])

  const reinsert = ({ card, index }) =>
    setCards((items) => [...items.slice(0, index), card, ...items.slice(index)])

  // A new set from the chat: show it and focus its first card.
  const addSet = (newCards) => {
    setCards((items) => [...items, ...newCards])
    setActiveSet(newCards[0].message_id || 'all')
    setFocusId(newCards[0].id)
  }

  const toggleDone = async (id) => {
    const conversationId = chats.activeRef.current
    const card = cards.find((item) => item.id === id)
    if (!card) return
    const status = card.status === 'done' ? 'unread' : 'done'
    setCards((items) => items.map((item) => item.id === id ? { ...item, status } : item))
    try {
      await updateCard(id, status)
    } catch (error) {
      if (!chats.isActive(conversationId)) return
      setCards((items) => items.map((item) => item.id === id ? card : item))
      chats.sayError(error)
    }
  }

  // Removed cards are hidden; the backend keeps them so they aren't generated again.
  const remove = async (id) => {
    const conversationId = chats.activeRef.current
    const index = cards.findIndex((item) => item.id === id)
    if (index < 0) return
    const entry = { card: cards[index], index }
    setCards((items) => items.filter((item) => item.id !== id))
    setRemoved(entry)
    try {
      await removeCard(id)
      chats.refresh().catch(() => {})
    } catch (error) {
      if (!chats.isActive(conversationId)) return
      reinsert(entry)
      setRemoved(null)
      chats.sayError(error)
    }
  }

  const undoRemove = async () => {
    if (!removed) return
    const conversationId = chats.activeRef.current
    setRemoved(null)
    try {
      await updateCard(removed.card.id, removed.card.status === 'done' ? 'done' : 'unread')
      if (chats.isActive(conversationId)) reinsert(removed)
      chats.refresh().catch(() => {})
    } catch (error) {
      if (chats.isActive(conversationId)) chats.sayError(error)
    }
  }

  const clear = async () => {
    const conversationId = chats.activeRef.current
    if (!conversationId) return
    try {
      await clearConversationCards(conversationId)
      if (chats.isActive(conversationId)) {
        setCards([])
        setRemoved(null)
        setActiveSet('all')
      }
      await chats.refresh()
    } catch (error) {
      if (chats.isActive(conversationId)) chats.sayError(error)
    }
  }

  // A deleted file's cards stay; their link goes (the backend does the same in the database).
  const unlinkFile = (fileId) => setCards((items) => items.map((card) =>
    card.source_url?.startsWith(`/files/${fileId}/`)
      ? { ...card, source_url: null, source: `${card.source} · file deleted` }
      : card))

  return {
    cards, focusId, activeSet, setActiveSet, removed, addSet, toggleDone, remove, undoRemove, clear, unlinkFile,
  }
}
