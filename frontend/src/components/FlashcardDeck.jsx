import { useEffect, useRef, useState } from 'react'
import { Swiper, SwiperSlide } from 'swiper/react'
import { Navigation, Pagination, Keyboard, A11y } from 'swiper/modules'
import 'swiper/css'
import 'swiper/css/navigation'
import 'swiper/css/pagination'

export default function FlashcardDeck({ cards, focusId, onToggleDone, onClear }) {
  const [showDone, setShowDone] = useState(false)
  const [revealed, setRevealed] = useState({})
  const swiperRef = useRef(null)
  const visible = showDone ? cards : cards.filter((card) => card.status !== 'done')
  const remaining = cards.filter((card) => card.status !== 'done').length

  useEffect(() => {
    if (!focusId || !swiperRef.current) return
    const index = visible.findIndex((card) => card.id === focusId)
    if (index >= 0) swiperRef.current.slideTo(index)
  }, [focusId])

  const flip = (id) => setRevealed((state) => ({ ...state, [id]: !state[id] }))

  return (
    <section className="panel deck-panel">
      <div className="deck-header">
        <h2>Flashcard history</h2>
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
              <><div className="ghost-card" /><p>Generated flashcards will appear here.</p></>
            ) : (
              <p>You have reviewed every card. You can show reviewed cards below.</p>
            )}
          </div>
        ) : (
          <Swiper
            modules={[Navigation, Pagination, Keyboard, A11y]}
            onSwiper={(swiper) => { swiperRef.current = swiper }}
            navigation
            pagination={{ type: 'fraction' }}
            keyboard={{ enabled: true }}
            spaceBetween={24}
            slidesPerView={1}
            className="deck-swiper"
          >
            {visible.map((card) => {
              const isRevealed = Boolean(revealed[card.id])
              return (
                <SwiperSlide key={card.id}>
                  <article
                    className={`flashcard ${isRevealed ? 'revealed' : ''} ${card.status === 'done' ? 'done' : ''}`}
                    onClick={() => flip(card.id)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault(); flip(card.id)
                      }
                    }}
                    role="button"
                    tabIndex={0}
                    aria-label={isRevealed ? 'Hide answer' : 'Reveal answer'}
                  >
                    <button
                      className="cross-btn"
                      onClick={(event) => { event.stopPropagation(); onToggleDone(card.id) }}
                      title={card.status === 'done' ? 'Mark for review' : 'Mark reviewed'}
                      aria-label={card.status === 'done' ? 'Mark for review' : 'Mark reviewed'}
                    >
                      {card.status === 'done' ? '↺' : '✓'}
                    </button>

                    <span className="card-side">{isRevealed ? 'Answer' : 'Question'}</span>
                    <div className="card-face">
                      {isRevealed ? (
                        <>
                          <p className="card-content">{card.back}</p>
                          {card.source_url ? (
                            <a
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

      {cards.length > 0 && (
        <div className="deck-footer">
          <label className="toggle">
            <input type="checkbox" checked={showDone} onChange={(event) => setShowDone(event.target.checked)} />
            Show reviewed cards
          </label>
          <button className="text-btn" onClick={() => window.confirm('Remove this conversation’s flashcards?') && onClear()}>
            Clear history
          </button>
        </div>
      )}
    </section>
  )
}
