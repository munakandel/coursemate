import { useEffect, useRef, useState } from 'react'
import FilesPanel from './components/FilesPanel'
import ChatPanel from './components/ChatPanel'
import FlashcardDeck from './components/FlashcardDeck'
import { askQuestion, deleteFile, getFiles, uploadFile, USE_MOCK } from './api'
import './App.css'

const STORAGE_KEY = 'coursemate_cards'
const CHAT_KEY = 'coursemate_chat'
const MAX_SAVED_MESSAGES = 100
const msgId = () => Math.random().toString(36).slice(2)

function loadCards() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) || []
  } catch {
    return []
  }
}

function loadMessages() {
  try {
    return JSON.parse(localStorage.getItem(CHAT_KEY)) || []
  } catch {
    return []
  }
}

export default function App() {
  const [files, setFiles] = useState([])
  const [filesLoading, setFilesLoading] = useState(true)   // true until the backend sends the file list
  const [cards, setCards] = useState(loadCards)        // {id, question, title, content, source, status}
  const [messages, setMessages] = useState(loadMessages)  // {id, role, text, kind}
  const [loading, setLoading] = useState(false)
  const [focusId, setFocusId] = useState(null)
  const [tab, setTab] = useState('deck')               // mobile only: files | deck | chat
  const uploadQueue = useRef(Promise.resolve())        // uploads run one after another
  const [toasts, setToasts] = useState([])             // small popups for upload problems  
  const say = (role, text, kind) => setMessages((m) => [...m, { id: msgId(), role, text, kind }])

  // Show a popup in the corner; it closes by itself after 5 seconds.
  const closeToast = (id) => setToasts((t) => t.filter((x) => x.id !== id))
  const showToast = (text) => {
    const id = msgId()
    setToasts((t) => [...t, { id, text }])
    setTimeout(() => closeToast(id), 10000)
  }
  // Save cards so a page refresh keeps the deck.
  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(cards)) } catch { /* storage unavailable */ }
  }, [cards])


  // Save the chat too, so a refresh keeps the conversation.
  useEffect(() => {
    try {
      localStorage.setItem(CHAT_KEY, JSON.stringify(messages.slice(-MAX_SAVED_MESSAGES)))
    } catch { /* storage unavailable */ }
  }, [messages])

  useEffect(() => {
    getFiles()
      .then((d) => setFiles(d.files))
      .catch((e) => say('bot', e.message, 'error'))
      .finally(() => setFilesLoading(false))
  }, [])

  // Every dropped file shows up right away as "Waiting…". Files are then uploaded
  // one at a time: "Uploading…" while it's their turn, then "Ready" (or "Error").
  const handleUpload = (file) => {
    const tempId = 'tmp_' + msgId()
    setFiles((f) => [...f, { file_id: tempId, filename: file.name, status: 'waiting', chunks: 0 }])

    uploadQueue.current = uploadQueue.current.then(async () => {
      setFiles((f) => f.map((x) => (x.file_id === tempId ? { ...x, status: 'uploading' } : x)))
      try {
        const saved = await uploadFile(file)
        setFiles((f) => f.map((x) => (x.file_id === tempId ? saved : x)))
      } catch (e) {
        setFiles((f) => f.filter((x) => x.file_id !== tempId))
        showToast(`${file.name}: ${e.message}`)
      }
    })
  }

  // A card belongs to a file if it has that file's id. Older cards (made before
  // cards had a file_id) are matched by the file name at the start of their source.
  const isFromFile = (card, file) =>
    card.file_id ? card.file_id === file.file_id : (card.source || '').startsWith(file.filename + ',')

  const handleDelete = async (file) => {
    if (!window.confirm(`Delete ${file.filename}?`)) return
    try {
      await deleteFile(file.file_id)
      setFiles((f) => f.filter((x) => x.file_id !== file.file_id))
      // Keep the flashcards, but mark them so their source is no longer a link.
      setCards((prev) => prev.map((c) => (isFromFile(c, file) ? { ...c, sourceDeleted: true } : c)))
    } catch (e) {
      say('bot', e.message, 'error')
    }
  }

  const handleAsk = async (question) => {
    say('user', question)
    setLoading(true)
    try {
      const res = await askQuestion(question)
      if (res.answerable) {
        const newCards = res.cards.map((c) => ({ ...c, question, status: 'unread' }))
        setCards((prev) => [...prev, ...newCards])
        setFocusId(newCards[0].id)
        say('bot', `${newCards.length} flashcards created. Swipe through them in the deck.`, 'success')
        setTab('deck')
      } else {
        say('bot', res.message, 'refusal')
      }
    } catch (e) {
      say('bot', e.message, 'error')
    } finally {
      setLoading(false)
    }
  }
  // "More cards": ask the same question again, telling the backend which cards we already have.
  const handleMore = async (question) => {
    const have = cards.filter((c) => c.question === question).map((c) => `${c.title}: ${c.content}`)
    setLoading(true)
    try {
      const res = await askQuestion(question, have)
      if (res.answerable) {
        const newCards = res.cards.map((c) => ({ ...c, question, status: 'unread' }))
        setCards((prev) => [...prev, ...newCards])
        setFocusId(newCards[0].id)
        say('bot', `${newCards.length} more flashcards for "${question}".`, 'success')
      } else {
        say('bot', res.message, 'refusal')
      }
    } catch (e) {
      say('bot', e.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const toggleDone = (id) =>
    setCards((prev) => prev.map((c) => (c.id === id ? { ...c, status: c.status === 'done' ? 'unread' : 'done' } : c)))

  return (
    <div className="app">
      <header className="topbar">
        <h1>Course<span>Mate</span></h1>
        <p>Your course material, one flashcard at a time</p>
        {USE_MOCK && <span className="mock-badge">Mock data</span>}
      </header>

      <nav className="tabs" aria-label="Sections">
        {['files', 'deck', 'chat'].map((t) => (
          <button key={t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>
            {t === 'files' ? 'Files' : t === 'deck' ? 'Flashcards' : 'Chat'}
          </button>
        ))}
      </nav>

      <main className={`layout show-${tab}`}>
        <FilesPanel files={files} loading={filesLoading} onUpload={handleUpload} onDelete={handleDelete} />        <FlashcardDeck
          cards={cards}
          focusId={focusId}
          loading={loading}
          onMore={handleMore}
          onToggleDone={toggleDone}
          onClear={() => setCards([])}
        />        <ChatPanel messages={messages} loading={loading} onAsk={handleAsk} onClear={() => setMessages([])} />
      </main>
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className="toast" role="alert">
            <span>{t.text}</span>
            <button onClick={() => closeToast(t.id)} aria-label="Close">✕</button>
          </div>
        ))}
      </div>
    </div>)
}
