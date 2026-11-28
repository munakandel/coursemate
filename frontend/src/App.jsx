import { useEffect, useRef, useState } from 'react'
import FilesPanel from './components/FilesPanel'
import ChatPanel from './components/ChatPanel'
import FlashcardDeck from './components/FlashcardDeck'
import ModelPicker from './components/ModelPicker'
import {
  addWebpage, askQuestion, clearConversationCards, createConversation, deleteConversation, deleteFile,
  getConversation, getConversations, getFiles, getGoogleFiles, getGoogleStatus, importGoogleFile,
  connectGoogle, removeCard, setConversationFiles, updateCard, uploadFile, API_ORIGIN, USE_MOCK,
} from './api'
import './App.css'

const msgId = () => Math.random().toString(36).slice(2)

export default function App() {
  const [conversations, setConversations] = useState([])
  const [activeId, setActiveId] = useState(null)
  const [files, setFiles] = useState([])
  const [attachedIds, setAttachedIds] = useState([])
  const [cards, setCards] = useState([])
  const [messages, setMessages] = useState([])
  const [googleStatus, setGoogleStatus] = useState({ configured: false, connected: false })
  const [driveFiles, setDriveFiles] = useState([])
  const [driveLoading, setDriveLoading] = useState(false)
  // Conversation ids with an /ask in flight; the typing indicator only shows in that conversation.
  const [pendingIds, setPendingIds] = useState([])
  const [focusId, setFocusId] = useState(null)
  const [activeSet, setActiveSet] = useState('all')    // 'all' or the message_id of one set
  const [removed, setRemoved] = useState(null)        // { card, index } for Undo
  const [tab, setTab] = useState('deck')

  // The conversation on screen right now. Async handlers compare against it after
  // awaiting, so a slow response never lands in a conversation the user switched to.
  const activeRef = useRef(null)
  const isActive = (id) => activeRef.current === id

  const say = (role, text, kind, id = msgId()) =>
    setMessages((items) => [...items, { id, role, text, kind }])

  const refreshConversations = async () => {
    const data = await getConversations()
    setConversations(data.conversations)
    return data.conversations
  }

  const openConversation = async (id) => {
    activeRef.current = id
    setActiveId(id)
    setActiveSet('all')
    setRemoved(null)
    const detail = await getConversation(id)
    if (!isActive(id)) return            // user clicked another conversation meanwhile
    setMessages(detail.messages)
    setCards(detail.cards)
    setAttachedIds(detail.attached_file_ids)
  }

  useEffect(() => {
    Promise.all([getFiles(), getConversations(), getGoogleStatus()])
      .then(async ([fileData, conversationData, google]) => {
        setFiles(fileData.files)
        setGoogleStatus(google)
        let list = conversationData.conversations
        if (!list.length) list = [await createConversation()]
        setConversations(list)
        await openConversation(list[0].id)
      })
      .catch((error) => say('assistant', error.message, 'error'))
  }, [])

  useEffect(() => {
    const connected = async (event) => {
      if (event.origin !== API_ORIGIN || event.data !== 'coursemate-google-connected') return
      const status = await getGoogleStatus()
      setGoogleStatus(status)
      if (status.connected) {
        const result = await getGoogleFiles()
        setDriveFiles(result.files)
      }
    }
    window.addEventListener('message', connected)
    return () => window.removeEventListener('message', connected)
  }, [])

  const handleNewConversation = async () => {
    const conversation = await createConversation()
    await refreshConversations()
    await openConversation(conversation.id)
    setTab('chat')
  }

  const handleUpload = async (file) => {
    const conversationId = activeRef.current
    if (!conversationId) return
    const tempId = 'tmp_' + msgId()
    setFiles((items) => [...items, {
      file_id: tempId, filename: file.name, status: 'uploading', chunks: 0,
    }])
    try {
      const saved = await uploadFile(file, conversationId)
      setFiles((items) => items.map((item) => item.file_id === tempId ? saved : item))
      if (isActive(conversationId)) setAttachedIds((ids) => [...ids, saved.file_id])
    } catch (error) {
      setFiles((items) => items.filter((item) => item.file_id !== tempId))
      say('assistant', `Upload failed for ${file.name}: ${error.message}`, 'error')
    }
  }

  const handleDelete = async (file) => {
    if (!window.confirm(`Delete ${file.filename} from CourseMate?`)) return
    try {
      await deleteFile(file.file_id)
      setFiles((items) => items.filter((item) => item.file_id !== file.file_id))
      setAttachedIds((ids) => ids.filter((id) => id !== file.file_id))
    } catch (error) {
      say('assistant', error.message, 'error')
    }
  }

  const handleToggleFile = async (fileId) => {
    const next = attachedIds.includes(fileId)
      ? attachedIds.filter((id) => id !== fileId)
      : [...attachedIds, fileId]
    setAttachedIds(next)
    try {
      await setConversationFiles(activeId, next)
    } catch (error) {
      setAttachedIds(attachedIds)
      say('assistant', error.message, 'error')
    }
  }

  // Returns true on success so the panel can clear (or keep) the pasted link.
  const handleAddWebpage = async (url) => {
    const conversationId = activeRef.current
    if (!conversationId) return false
    const tempId = 'tmp_' + msgId()
    setFiles((items) => [...items, { file_id: tempId, filename: url, status: 'fetching', chunks: 0 }])
    try {
      const saved = await addWebpage(url, conversationId)
      setFiles((items) => items.map((item) => item.file_id === tempId ? saved : item))
      if (isActive(conversationId)) setAttachedIds((ids) => [...ids, saved.file_id])
      return true
    } catch (error) {
      setFiles((items) => items.filter((item) => item.file_id !== tempId))
      if (isActive(conversationId)) say('assistant', `Could not add ${url}: ${error.message}`, 'error')
      return false
    }
  }

  const handleGoogleConnect = async () => {
    const result = await connectGoogle()
    window.open(result.authorization_url, 'coursemate-google', 'popup,width=560,height=720')
  }

  const handleBrowseDrive = async (query = '') => {
    setDriveLoading(true)
    try {
      const result = await getGoogleFiles(query)
      setDriveFiles(result.files)
    } finally {
      setDriveLoading(false)
    }
  }

  const handleDriveImport = async (driveFile) => {
    const conversationId = activeRef.current
    setDriveLoading(true)
    try {
      const saved = await importGoogleFile(conversationId, driveFile.id)
      setFiles((items) => [...items, saved])
      if (isActive(conversationId)) setAttachedIds((ids) => [...ids, saved.file_id])
    } catch (error) {
      say('assistant', `Drive import failed: ${error.message}`, 'error')
    } finally {
      setDriveLoading(false)
    }
  }

  const handleAsk = async (question) => {
    const conversationId = activeRef.current
    say('user', question)
    setPendingIds((ids) => [...ids, conversationId])
    try {
      const response = await askQuestion(question, conversationId)
      // The backend has saved the reply either way; only paint it if it's still on screen.
      if (!isActive(conversationId)) return
      // A success message carries its set's id, so clicking it opens that set.
      const setId = response.answerable ? response.cards[0].message_id : undefined
      say('assistant', response.message, response.kind || (response.answerable ? 'success' : 'refusal'), setId)
      if (response.answerable) {
        setCards((previous) => [...previous, ...response.cards])
        setActiveSet(setId || 'all')
        setFocusId(response.cards[0].id)
        setTab('deck')
      }
    } catch (error) {
      if (isActive(conversationId)) say('assistant', error.message, 'error')
    } finally {
      setPendingIds((ids) => ids.filter((id) => id !== conversationId))
      refreshConversations().catch(() => {})
    }
  }

  const toggleDone = async (id) => {
    const card = cards.find((item) => item.id === id)
    if (!card) return
    const status = card.status === 'done' ? 'unread' : 'done'
    setCards((items) => items.map((item) => item.id === id ? { ...item, status } : item))
    try {
      await updateCard(id, status)
    } catch (error) {
      setCards((items) => items.map((item) => item.id === id ? card : item))
      say('assistant', error.message, 'error')
    }
  }

  // Removed cards are hidden, and the backend keeps them so they aren't generated again.
  const handleRemoveCard = async (id) => {
    const index = cards.findIndex((item) => item.id === id)
    if (index < 0) return
    const card = cards[index]
    setCards((items) => items.filter((item) => item.id !== id))
    setRemoved({ card, index })
    try {
      await removeCard(id)
      refreshConversations().catch(() => {})
    } catch (error) {
      setCards((items) => [...items.slice(0, index), card, ...items.slice(index)])
      setRemoved(null)
      say('assistant', error.message, 'error')
    }
  }

  const handleUndoRemove = async () => {
    if (!removed) return
    const { card, index } = removed
    setRemoved(null)
    try {
      await updateCard(card.id, card.status === 'done' ? 'done' : 'unread')
      setCards((items) => [...items.slice(0, index), card, ...items.slice(index)])
      refreshConversations().catch(() => {})
    } catch (error) {
      say('assistant', error.message, 'error')
    }
  }

  const handleDeleteConversation = async (id) => {
    const conversation = conversations.find((item) => item.id === id)
    const name = conversation ? `“${conversation.title}”` : 'this chat'
    if (!window.confirm(`Delete ${name} with its messages and flashcards? Your files stay in the library.`)) return
    await deleteConversation(id)
    let list = await refreshConversations()
    if (!list.length) {
      list = [await createConversation()]
      setConversations(list)
    }
    if (activeRef.current === id) await openConversation(list[0].id)
  }

  const clearCards = async () => {
    try {
      await clearConversationCards(activeId)
      setCards([])
      setRemoved(null)
      setActiveSet('all')
      await refreshConversations()
    } catch (error) {
      say('assistant', error.message, 'error')
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        <h1>Course<span>Mate</span></h1>
        <p>Your course material, one flashcard at a time</p>
        {USE_MOCK && <span className="mock-badge">Mock data</span>}
        <ModelPicker onError={(message) => say('assistant', message, 'error')} />
      </header>

      <nav className="tabs" aria-label="Sections">
        {['files', 'deck', 'chat'].map((name) => (
          <button key={name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>
            {name === 'files' ? 'Library' : name === 'deck' ? 'Flashcards' : 'Chat'}
          </button>
        ))}
      </nav>

      <main className={`layout show-${tab}`}>
        <FilesPanel
          conversations={conversations}
          activeId={activeId}
          onSelectConversation={(id) => openConversation(id).catch((e) => say('assistant', e.message, 'error'))}
          onNewConversation={() => handleNewConversation().catch((e) => say('assistant', e.message, 'error'))}
          onDeleteConversation={(id) => handleDeleteConversation(id).catch((e) => say('assistant', e.message, 'error'))}
          files={files}
          attachedIds={attachedIds}
          onToggleFile={handleToggleFile}
          onUpload={handleUpload}
          onDelete={handleDelete}
          onAddWebpage={handleAddWebpage}
          googleStatus={googleStatus}
          driveFiles={driveFiles}
          driveLoading={driveLoading}
          onGoogleConnect={() => handleGoogleConnect().catch((e) => say('assistant', e.message, 'error'))}
          onBrowseDrive={(q) => handleBrowseDrive(q).catch((e) => say('assistant', e.message, 'error'))}
          onDriveImport={handleDriveImport}
        />
        <FlashcardDeck
          cards={cards}
          focusId={focusId}
          activeSet={activeSet}
          onSelectSet={setActiveSet}
          onToggleDone={toggleDone}
          onRemove={handleRemoveCard}
          removed={removed}
          onUndoRemove={handleUndoRemove}
          onClear={clearCards}
        />
        <ChatPanel
          messages={messages}
          loading={pendingIds.includes(activeId)}
          onAsk={handleAsk}
          setIds={new Set(cards.map((card) => card.message_id))}
          onShowSet={(id) => { setActiveSet(id); setTab('deck') }}
        />
      </main>
    </div>
  )
}
