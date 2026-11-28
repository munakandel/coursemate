import { useState } from 'react'
import ChatPanel from './components/ChatPanel'
import FilesPanel from './components/FilesPanel'
import FlashcardDeck from './components/FlashcardDeck'
import ModelPicker from './components/ModelPicker'
import useChats from './hooks/useChats'
import useDeck from './hooks/useDeck'
import useLibrary from './hooks/useLibrary'
import './App.css'

const TABS = { files: 'Library', deck: 'Flashcards', chat: 'Chat' }   // one panel at a time on phones

export default function App() {
  const chats = useChats()
  const library = useLibrary(chats)
  const deck = useDeck(chats)
  const [tab, setTab] = useState('deck')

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
        <ModelPicker onError={(message) => chats.say('assistant', message, 'error')} />
      </header>

      <nav className="tabs" aria-label="Sections">
        {Object.entries(TABS).map(([name, label]) => (
          <button key={name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>{label}</button>
        ))}
      </nav>

      <main className={`layout show-${tab}`}>
        <FilesPanel
          conversations={chats.conversations}
          activeId={chats.activeId}
          onSelectConversation={guard(chats.open)}
          onNewConversation={guard(async () => { await chats.create(); setTab('chat') })}
          onDeleteConversation={guard(chats.remove)}
          files={library.files}
          attachedIds={library.attachedIds}
          onToggleFile={library.toggle}
          onUpload={library.upload}
          onDelete={library.remove}
          onAddWebpage={library.addLink}
          googleStatus={library.googleStatus}
          onDrivePick={guard(library.pickFromDrive)}
        />
        <FlashcardDeck
          cards={deck.cards}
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
          onAsk={ask}
          setIds={new Set(deck.cards.map((card) => card.message_id))}
          onShowSet={showSet}
        />
      </main>
    </div>
  )
}
