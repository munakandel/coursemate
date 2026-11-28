import { useEffect, useState } from 'react'
import FilesPanel from './components/FilesPanel'
import ChatPanel from './components/ChatPanel'
import FlashcardDeck from './components/FlashcardDeck'
import {
  askQuestion, clearConversationCards, createConversation, deleteFile, getConversation,
  getConversations, getFiles, getGoogleFiles, getGoogleStatus, importGoogleFile,
  connectGoogle, setConversationFiles, updateCard, updateConversation, uploadFile, USE_MOCK,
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
  const [webEnabled, setWebEnabled] = useState(false)
  const [googleStatus, setGoogleStatus] = useState({ configured: false, connected: false })
  const [driveFiles, setDriveFiles] = useState([])
  const [driveLoading, setDriveLoading] = useState(false)
  const [loading, setLoading] = useState(false)
  const [focusId, setFocusId] = useState(null)
  const [tab, setTab] = useState('deck')

  const say = (role, text, kind) =>
    setMessages((items) => [...items, { id: msgId(), role, text, kind }])

  const refreshConversations = async () => {
    const data = await getConversations()
    setConversations(data.conversations)
    return data.conversations
  }

  const openConversation = async (id) => {
    setActiveId(id)
    const detail = await getConversation(id)
    setMessages(detail.messages)
    setCards(detail.cards)
    setAttachedIds(detail.attached_file_ids)
    setWebEnabled(detail.web_enabled)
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
      if (event.data !== 'coursemate-google-connected') return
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
    const tempId = 'tmp_' + msgId()
    setFiles((items) => [...items, {
      file_id: tempId, filename: file.name, status: 'uploading', chunks: 0,
    }])
    try {
      const saved = await uploadFile(file, activeId)
      setFiles((items) => items.map((item) => item.file_id === tempId ? saved : item))
      setAttachedIds((ids) => [...ids, saved.file_id])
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

  const handleWebChange = async (enabled) => {
    setWebEnabled(enabled)
    try {
      await updateConversation(activeId, { web_enabled: enabled })
    } catch (error) {
      setWebEnabled(!enabled)
      say('assistant', error.message, 'error')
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
    setDriveLoading(true)
    try {
      const saved = await importGoogleFile(activeId, driveFile.id)
      setFiles((items) => [...items, saved])
      setAttachedIds((ids) => [...ids, saved.file_id])
    } catch (error) {
      say('assistant', `Drive import failed: ${error.message}`, 'error')
    } finally {
      setDriveLoading(false)
    }
  }

  const handleAsk = async (question) => {
    say('user', question)
    setLoading(true)
    try {
      const response = await askQuestion(question, activeId, webEnabled)
      say('assistant', response.message, response.answerable ? 'success' : 'refusal')
      if (response.answerable) {
        setCards((previous) => [...previous, ...response.cards])
        setFocusId(response.cards[0].id)
        setTab('deck')
      }
      await refreshConversations()
    } catch (error) {
      say('assistant', error.message, 'error')
    } finally {
      setLoading(false)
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

  const clearCards = async () => {
    await clearConversationCards(activeId)
    setCards([])
    await refreshConversations()
  }

  return (
    <div className="app">
      <header className="topbar">
        <h1>Course<span>Mate</span></h1>
        <p>Your course material, one flashcard at a time</p>
        {USE_MOCK && <span className="mock-badge">Mock data</span>}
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
          files={files}
          attachedIds={attachedIds}
          onToggleFile={handleToggleFile}
          onUpload={handleUpload}
          onDelete={handleDelete}
          webEnabled={webEnabled}
          onWebChange={handleWebChange}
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
          onToggleDone={toggleDone}
          onClear={clearCards}
        />
        <ChatPanel messages={messages} loading={loading} onAsk={handleAsk} webEnabled={webEnabled} />
      </main>
    </div>
  )
}
