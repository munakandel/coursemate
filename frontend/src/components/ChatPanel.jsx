import { useEffect, useRef, useState } from 'react'

export default function ChatPanel({ messages, loading, opening, onAsk, setIds, onShowSet }) {
  const [text, setText] = useState('')
  const endRef = useRef(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const submit = (e) => {
    e.preventDefault()
    const q = text.trim()
    if (!q || loading || opening) return
    onAsk(q)
    setText('')
  }

  return (
    <section className="panel chat-panel">
      <div className="chat-heading">
        <h2>Chat history</h2>
      </div>

      <div className="messages">
        {opening && <p className="empty" role="status">Opening chat…</p>}
        {!opening && messages.length === 0 && (
          <p className="empty">Ask anything about your uploaded files. Answers appear as flashcards.</p>
        )}
        {messages.map((m) => {
          const opensSet = m.kind === 'success' && setIds?.has(m.id)
          return (
            <div
              key={m.id}
              className={`msg ${m.role} ${m.kind || ''} ${opensSet ? 'clickable' : ''}`}
              onClick={opensSet ? () => onShowSet(m.id) : undefined}
              title={opensSet ? 'Show these flashcards' : undefined}
            >
              {m.text}
            </div>
          )
        })}
        {loading && <div className="msg bot typing"><span /><span /><span /></div>}
        <div ref={endRef} />
      </div>

      <form className="chat-form" onSubmit={submit}>
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. What is A* search?"
          aria-label="Your question"
          disabled={loading || opening}
        />
        <button type="submit" disabled={loading || opening || !text.trim()}>Ask</button>
      </form>
    </section>
  )
}
