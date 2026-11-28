import { useEffect, useRef, useState } from 'react'

export default function ChatPanel({ messages, loading, onAsk, webEnabled }) {
  const [text, setText] = useState('')
  const endRef = useRef(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const submit = (e) => {
    e.preventDefault()
    const q = text.trim()
    if (!q || loading) return
    onAsk(q)
    setText('')
  }

  return (
    <section className="panel chat-panel">
      <div className="chat-heading">
        <h2>Chat history</h2>
        {webEnabled && <span className="web-badge">Web enabled</span>}
      </div>

      <div className="messages">
        {messages.length === 0 && (
          <p className="empty">Ask anything about your uploaded files. Answers appear as flashcards.</p>
        )}
        {messages.map((m) => (
          <div key={m.id} className={`msg ${m.role} ${m.kind || ''}`}>
            {m.text}
          </div>
        ))}
        {loading && <div className="msg bot typing"><span /><span /><span /></div>}
        <div ref={endRef} />
      </div>

      <form className="chat-form" onSubmit={submit}>
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. What is A* search?"
          aria-label="Your question"
          disabled={loading}
        />
        <button type="submit" disabled={loading || !text.trim()}>Ask</button>
      </form>
    </section>
  )
}
