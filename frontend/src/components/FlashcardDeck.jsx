import { useEffect, useRef, useState } from 'react'
import { Swiper, SwiperSlide } from 'swiper/react'
import { Navigation, Pagination, Keyboard, A11y } from 'swiper/modules'
import 'swiper/css'
import 'swiper/css/navigation'
import 'swiper/css/pagination'
import { sourceUrl } from '../api'

export default function FlashcardDeck({ cards, focusId, onToggleDone, onClear }) {
  const [showDone, setShowDone] = useState(false)
  const swiperRef = useRef(null)

  const visible = showDone ? cards : cards.filter((c) => c.status !== 'done')
  const remaining = cards.filter((c) => c.status !== 'done').length

  // When new cards arrive, jump to the first one.
  useEffect(() => {
    if (!focusId || !swiperRef.current) return
    const idx = visible.findIndex((c) => c.id === focusId)
    if (idx >= 0) swiperRef.current.slideTo(idx)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusId])

  const crossOff = (card) => {
    onToggleDone(card.id)
    // When done cards are hidden, the next card slides into this position automatically.
  }

  return (
    <section className="panel deck-panel">
      <div className="deck-header">
        <h2>Flashcards</h2>
        {cards.length > 0 && (
          <span className="progress">
            {remaining === 0 ? 'All done!' : `${remaining} of ${cards.length} remaining`}
          </span>
        )}
      </div>

      {cards.length > 0 && (
        <div className="progress-bar" aria-hidden="true">
          <div style={{ width: `${((cards.length - remaining) / cards.length) * 100}%` }} />
        </div>
      )}

      <div className="deck-body">
        {visible.length === 0 ? (
          <div className="deck-empty">
            {cards.length === 0 ? (
              <>
                <div className="ghost-card" />
                <p>Your flashcards will appear here.</p>
              </>
            ) : (
              <p>🎉 You've finished every card. Ask another question or show done cards.</p>
            )}
          </div>
        ) : (
          <Swiper
            modules={[Navigation, Pagination, Keyboard, A11y]}
            onSwiper={(s) => (swiperRef.current = s)}
            navigation
            pagination={{ type: 'fraction' }}
            keyboard={{ enabled: true }}
            spaceBetween={24}
            slidesPerView={1}
            className="deck-swiper"
          >
            {visible.map((card) => (
              <SwiperSlide key={card.id}>
                <article className={`flashcard ${card.status === 'done' ? 'done' : ''}`}>
                  <button
                    className="cross-btn"
                    onClick={() => crossOff(card)}
                    title={card.status === 'done' ? 'Mark as unread' : 'Cross off (done reading)'}
                    aria-label={card.status === 'done' ? 'Mark as unread' : 'Cross off this card'}
                  >
                    {card.status === 'done' ? '↺' : '✕'}
                  </button>
                  <span className="card-question">Q: {card.question}</span>
                  <h3 className="card-title">{card.title}</h3>
                  <p className="card-content">{card.content}</p>
                  {sourceUrl(card) ? (
                    <a
                      className="card-source"
                      href={sourceUrl(card)}
                      target="_blank"
                      rel="noreferrer"
                      title={card.source.includes('slide') ? 'Download the slides' : 'Open this page'}
                    >
                      📄 {card.source} ↗
                    </a>
                  ) : (
                    <span className="card-source">
                      📄 {card.source}
                      {card.sourceDeleted && <span className="source-deleted"> · file deleted</span>}
                    </span>
                  )}
                  {card.status === 'done' && <span className="done-stamp">Read</span>}
                </article>
              </SwiperSlide>
            ))}
          </Swiper>
        )}
      </div>

      {cards.length > 0 && (
        <div className="deck-footer">
          <label className="toggle">
            <input type="checkbox" checked={showDone} onChange={(e) => setShowDone(e.target.checked)} />
            Show crossed-off cards
          </label>
          <button className="text-btn" onClick={() => window.confirm('Remove all flashcards?') && onClear()}>
            Clear deck
          </button>
        </div>
      )}
    </section>
  )
}
