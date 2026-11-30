import { useEffect, useMemo, useRef, useState } from 'react'
import { Swiper, SwiperSlide } from 'swiper/react'
import { Keyboard, A11y } from 'swiper/modules'
import 'swiper/css'

// Every request makes one set: the cards sharing the reply (message_id) that created them.
export function cardSets(cards) {
  const sets = []
  const byId = {}
  for (const card of cards) {
    const id = card.message_id || 'older'
    if (!byId[id]) {
      byId[id] = { id, number: sets.length + 1, label: card.label || 'Earlier cards', count: 0 }
      sets.push(byId[id])
    }
    byId[id].count += 1
  }
  return sets
}

export default function FlashcardDeck({
  cards, opening, focusId, activeSet, onSelectSet, onToggleDone, onRemove, removed, onUndoRemove, onClear,
}) {
  const [showDone, setShowDone] = useState(false)
  const [revealed, setRevealed] = useState({})
  const [index, setIndex] = useState(0)              // the card on screen, for Previous/Next
  const swiperRef = useRef(null)

  const sets = useMemo(() => cardSets(cards), [cards])
  const setOf = useMemo(() => Object.fromEntries(sets.map((s) => [s.id, s])), [sets])
  const inSet = activeSet && activeSet !== 'all' && setOf[activeSet]
    ? cards.filter((card) => (card.message_id || 'older') === activeSet)
    : cards
  const visible = showDone ? inSet : inSet.filter((card) => card.status !== 'done')
  const remaining = inSet.filter((card) => card.status !== 'done').length
  const position = Math.min(index, visible.length - 1)   // the list can shrink under it

  useEffect(() => {
    if (!focusId || !swiperRef.current) return
    const index = visible.findIndex((card) => card.id === focusId)
    if (index >= 0) swiperRef.current.slideTo(index)
  }, [focusId, activeSet])

  const flip = (id) => setRevealed((state) => ({ ...state, [id]: !state[id] }))

  return (
    <section className="panel deck-panel">
      <div className="deck-header">
        <h2>Flashcards</h2>
        {inSet.length > 0 && (
          <span className="progress">
            {remaining === 0 ? 'All done!' : `${remaining} of ${inSet.length} remaining`}
          </span>
        )}
      </div>

      {sets.length > 0 && (
        <label className="set-picker">
          <span>Set</span>
          <select value={setOf[activeSet] ? activeSet : 'all'} onChange={(e) => onSelectSet(e.target.value)}>
            <option value="all">All sets ({cards.length} {cards.length === 1 ? 'card' : 'cards'})</option>
            {sets.map((s) => (
              <option key={s.id} value={s.id}>Set {s.number} · {s.label} ({s.count})</option>
            ))}
          </select>
        </label>
      )}

      {inSet.length > 0 && (
        <div className="progress-bar" aria-hidden="true">
          <div style={{ width: `${((inSet.length - remaining) / inSet.length) * 100}%` }} />
        </div>
      )}

      {removed && (
        <div className="undo-bar" role="status">
          <span>Removed “{removed.card.front.slice(0, 60)}{removed.card.front.length > 60 ? '…' : ''}”.
            It won’t be generated again in this chat.</span>
          <button className="text-btn undo" onClick={onUndoRemove}>Undo</button>
        </div>
      )}

      <div className="deck-body">
        {visible.length === 0 ? (
          <div className="deck-empty">
            {opening ? (
              <p role="status">Opening chat…</p>
            ) : cards.length === 0 ? (
              <><div className="ghost-card" /><p>Generated flashcards will appear here.</p></>
            ) : (
              <p>You have reviewed every card here. You can show reviewed cards below.</p>
            )}
          </div>
        ) : (
          <Swiper
            key={activeSet || 'all'}
            modules={[Keyboard, A11y]}
            onSwiper={(swiper) => { swiperRef.current = swiper; setIndex(swiper.activeIndex) }}
            onActiveIndexChange={(swiper) => setIndex(swiper.activeIndex)}
            keyboard={{ enabled: true }}
            spaceBetween={24}
            slidesPerView={1}
            className="deck-swiper"
          >
            {visible.map((card) => {
              const isRevealed = Boolean(revealed[card.id])
              const set = setOf[card.message_id || 'older']
              return (
                <SwiperSlide key={card.id}>
                  <article
                    className={`flashcard ${isRevealed ? 'revealed' : ''} ${card.status === 'done' ? 'done' : ''}`}
                    onClick={() => flip(card.id)}
                    onKeyDown={(event) => {
                      // Keys pressed on the card's own buttons belong to those buttons.
                      if (event.target !== event.currentTarget) return
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault(); flip(card.id)
                      }
                    }}
                    role="button"
                    tabIndex={0}
                    aria-label={isRevealed ? 'Hide answer' : 'Reveal answer'}
                  >
                    <div className="card-actions">
                      <button
                        className="cross-btn remove"
                        onClick={(event) => { event.stopPropagation(); onRemove(card.id) }}
                        title="Remove this card"
                        aria-label="Remove this card"
                      >
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                          strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6" />
                        </svg>
                      </button>
                      <button
                        className="cross-btn"
                        onClick={(event) => { event.stopPropagation(); onToggleDone(card.id) }}
                        title={card.status === 'done' ? 'Mark for review' : 'Mark reviewed'}
                        aria-label={card.status === 'done' ? 'Mark for review' : 'Mark reviewed'}
                      >
                        {card.status === 'done' ? '↺' : '✓'}
                      </button>
                    </div>

                    <div className="card-tags">
                      <span className="card-side">{isRevealed ? 'Answer' : 'Question'}</span>
                      {set && (
                        <button
                          className="set-tag"
                          title={`Show only set ${set.number}`}
                          onClick={(event) => { event.stopPropagation(); onSelectSet(set.id) }}
                        >
                          Set {set.number} · {set.label}
                        </button>
                      )}
                    </div>
                    <div className="card-face">
                      {isRevealed ? (
                        <>
                          <p className="card-content">{card.back}</p>
                          {/* Only webpage sources are links; uploaded files show their citation as text. */}
                          {card.source_url && !card.source_url.startsWith('/') ? (<a
                            className="card-source"
                            href={card.source_url}
                            target="_blank"
                            rel="noreferrer"
                            onClick={(event) => event.stopPropagation()}
                          >
                            {card.source} ↗
                          </a>
                          ) : (
                            <span className="card-source">{card.source}</span>
                          )}
                        </>
                      ) : (
                        <h3 className="card-title">{card.front}</h3>
                      )}
                    </div>
                    <span className="flip-hint">{isRevealed ? 'Click to hide answer' : 'Click to reveal answer'}</span>
                    {card.status === 'done' && <span className="done-stamp">Reviewed</span>}
                  </article>
                </SwiperSlide>
              )
            })}
          </Swiper>
        )}
      </div>

      {visible.length > 0 && (
        <nav className="deck-nav" aria-label="Cards">
          <button onClick={() => swiperRef.current?.slidePrev()} disabled={position <= 0}>
            ‹ Previous
          </button>
          <span aria-live="polite">{position + 1} / {visible.length}</span>
          <button onClick={() => swiperRef.current?.slideNext()} disabled={position >= visible.length - 1}>
            Next ›
          </button>
        </nav>
      )}

      {cards.length > 0 && (
        <div className="deck-footer">
          <label className="toggle">
            <input type="checkbox" checked={showDone} onChange={(event) => setShowDone(event.target.checked)} />
            Show reviewed cards
          </label>
          <button className="text-btn" onClick={() => window.confirm('Delete all of this chat’s flashcards? This is a fresh start: removed cards may be generated again.') && onClear()}>
            Clear all cards
          </button>
        </div>
      )}
    </section>
  )
}
