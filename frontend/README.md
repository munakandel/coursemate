# CourseMate frontend (React + Vite + Swiper)

    npm install        # first time only
    npm run dev        # opens http://localhost:5173

The backend must be running at http://localhost:8000. To use another address, create
`frontend/.env.local` with `VITE_API_URL=http://host:port` and restart `npm run dev`.

All backend calls are in `src/api.js`; Google Drive's sign-in and picker are in
`src/googlePicker.js`.
