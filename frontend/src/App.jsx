import { useEffect, useState } from 'react'
import ChatPanel from './components/ChatPanel'
import FilesPanel from './components/FilesPanel'
import FlashcardDeck from './components/FlashcardDeck'
import ModelPicker from './components/ModelPicker'
import useChats from './hooks/useChats'
import useDeck from './hooks/useDeck'
import useLibrary from './hooks/useLibrary'
import useToasts from './hooks/useToasts'
import './App.css'

const TABS = { files: 'Library', deck: 'Flashcards', chat: 'Chat' }   // one panel at a time on phones

export default function App() {
  const chats = useChats()
  const toasts = useToasts()
  const library = useLibrary(chats, toasts.show)
  const deck = useDeck(chats)
  const [tab, setTab] = useState('deck')
  const [libraryOpen, setLibraryOpen] = useState(false)   // the drawer at mid widths

  useEffect(() => {
    if (!libraryOpen) return
    const onKey = (event) => { if (event.key === 'Escape') setLibraryOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [libraryOpen])

  // Any failure in a handler is shown in the chat instead of failing silently.
  const guard = (fn) => (...args) => fn(...args).catch(chats.sayError)

  const ask = async (question) => {
    const response = await chats.ask(question)
    if (response?.answerable) {
      deck.addSet(response.cards)
      setTab('deck')
    }
  }

  const showSet = (id) => { deck.setActiveSet(id); setTab('deck') }

  return (
    <div className="app">
      <header className="topbar">
        <h1>Course<span>Mate</span></h1>
        <p>Your course material, one flashcard at a time</p>
        <button className="library-toggle" onClick={() => setLibraryOpen(true)} aria-expanded={libraryOpen}>
          ☰ Library
        </button>
        <ModelPicker onError={(message) => chats.say('assistant', message, 'error')} />
      </header>

      <nav className="tabs" aria-label="Sections">
        {Object.entries(TABS).map(([name, label]) => (
          <button key={name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>{label}</button>
        ))}
      </nav>

      {libraryOpen && <div className="drawer-backdrop" onClick={() => setLibraryOpen(false)} />}
      <main className={`layout show-${tab}`}>
        <FilesPanel
          conversations={chats.conversations}
          activeId={chats.activeId}
          onSelectConversation={guard(async (id) => { setLibraryOpen(false); await chats.open(id) })}
          onNewConversation={guard(async () => { setLibraryOpen(false); await chats.create(); setTab('chat') })}
          drawerOpen={libraryOpen}
          onCloseDrawer={() => setLibraryOpen(false)}
          onDeleteConversation={guard(chats.remove)}
          files={library.files}
          filesLoading={library.loading}
          attachedIds={library.attachedIds}
          opening={chats.opening}
          onToggleFile={library.toggle}
          onUpload={library.upload}
          onDelete={async (file) => { if (await library.remove(file)) deck.unlinkFile(file.file_id) }}
          onAddWebpage={library.addLink}
          googleStatus={library.googleStatus}
          onDrivePick={guard(library.pickFromDrive)}
        />
        <FlashcardDeck
          cards={deck.cards}
          opening={chats.opening}
          focusId={deck.focusId}
          activeSet={deck.activeSet}
          onSelectSet={deck.setActiveSet}
          onToggleDone={deck.toggleDone}
          onRemove={deck.remove}
          removed={deck.removed}
          onUndoRemove={deck.undoRemove}
          onClear={deck.clear}
        />
        <ChatPanel
          messages={chats.messages}
          loading={chats.loading}
          opening={chats.opening}
          onAsk={ask}
          setIds={new Set(deck.cards.map((card) => card.message_id))}
          onShowSet={showSet}
        />
      </main>

      <div className="toasts" aria-live="polite">
        {toasts.toasts.map((toast) => (
          <div key={toast.id} className={`toast ${toast.kind}`} role={toast.kind === 'error' ? 'alert' : 'status'}>
            <span>{toast.text}</span>
            <button onClick={() => toasts.close(toast.id)} aria-label="Close">×</button>
          </div>
        ))}
      </div>
    </div>
  )
}
