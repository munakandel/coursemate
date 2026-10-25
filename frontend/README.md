# CourseMate frontend (React + Vite + Swiper)

    npm install        # first time only
    npm run dev        # opens http://localhost:5173

The backend must be running at http://localhost:8000.

## Working without the backend (mock mode)
Create a file `frontend/.env.local` containing:

    VITE_USE_MOCK=true

Restart `npm run dev`. The app now uses the JSON files in `mock/`
(questions mentioning "search", "A*" or "heuristic" get cards; anything else is refused).
Delete the file (or set it to false) to use the real backend again.

## Files
- `src/api.js` — every backend call (follows docs/API_CONTRACT.md)
- `src/App.jsx` — page layout and state (files, cards, chat messages)
- `src/components/FilesPanel.jsx` — upload, file list, delete
- `src/components/ChatPanel.jsx` — question box and messages
- `src/components/FlashcardDeck.jsx` — swipeable deck, cross-off, progress
- `src/App.css` — all styling
