import { useState } from 'react'

const localId = () => Math.random().toString(36).slice(2)

// Small popups in the corner for things that happen outside the chat (uploads, links).
// kind: 'error' (red) or 'info' (green). Each closes itself after 10 seconds.
export default function useToasts() {
  const [toasts, setToasts] = useState([])
  const close = (id) => setToasts((items) => items.filter((t) => t.id !== id))
  const show = (text, kind = 'error') => {
    const id = localId()
    setToasts((items) => [...items, { id, text, kind }])
    setTimeout(() => close(id), 10000)
  }
  return { toasts, show, close }
}
