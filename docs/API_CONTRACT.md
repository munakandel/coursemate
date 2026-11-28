# CourseMate API Contract (v2)

Base URL during development: `http://localhost:8000`.

## Conversations and history

- `GET /conversations` lists conversations with message and card counts.
- `POST /conversations` with `{"title":"New conversation"}` creates one.
- `GET /conversations/{id}` returns conversation metadata, `attached_file_ids`, `messages`, and `cards`.
- `PATCH /conversations/{id}` updates `title`.
- `PUT /conversations/{id}/files` with `{"file_ids":["f_123"]}` replaces the attached-file set.

Messages and cards are stored in `backend/data/coursemate.db`.

## Files

`POST /upload` accepts multipart fields `file` and `conversation_id`. PDF and PPTX are supported. The returned object contains `file_id`, `filename`, `status`, and `chunks`. If no text can be extracted the response is `400 {"detail": "..."}` and nothing is stored.

`POST /webpages` with `{"url":"https://…","conversation_id":"conv_123"}` fetches one page, indexes its readable text split at headings, and attaches it to the conversation. The file record has `origin: "web"` and the page URL in `external_id`. A URL serving a PDF is indexed as a PDF. Errors (bad URL, 404, unsupported content type, over 5 MB) return `400 {"detail": "..."}`.

- `GET /files` lists the local library.
- `DELETE /files/{file_id}` removes the file and its indexed chunks.

## Ask

`POST /ask`:

```json
{
  "question": "What makes an A* heuristic admissible?",
  "conversation_id": "conv_123"
}
```

Successful response:

```json
{
  "answerable": true,
  "question": "What makes an A* heuristic admissible?",
  "message": "Created 2 flashcards from Lecture.pdf, page 4",
  "conversation_id": "conv_123",
  "search_query": "What makes an A* heuristic admissible?",
  "cards": [
    {
      "id": "c_123",
      "front": "When is a heuristic admissible?",
      "back": "It never overestimates the true remaining cost.",
      "source": "Lecture.pdf, page 4",
      "source_url": null,
      "status": "unread"
    }
  ]
}
```

Cards from a webpage source (or a PDF fetched from a link) carry the URL in `source_url`. Without relevant evidence in the attached sources, `answerable` is false.

If the local LLM (Ollama) is unreachable the response is `503 {"detail": "..."}`; the question and the error are still saved to the conversation.

`search_query` is the question actually searched: follow-ups such as "Is it optimal?" are rewritten into a standalone question first.

Each card's `source` is always one of the retrieved evidence labels. The model cites evidence by block number and cards citing anything else are dropped.

## Flashcards

- `GET /flashcards?conversation_id={id}` lists saved cards.
- `PATCH /flashcards/{id}` accepts `{"status":"done"}` or `{"status":"unread"}`.
- `DELETE /conversations/{id}/flashcards` clears that conversation's card history.

## Google Drive

- `GET /google/status`
- `GET /google/connect`
- `GET /google/callback` is the OAuth redirect.
- `GET /google/files?q={query}`
- `POST /google/import` with `{"conversation_id":"conv_123","file_id":"google-id"}`
- `DELETE /google/connection`

Google Drive routes require `backend/client_secret.json` and the optional Google packages in `backend/requirements.txt`.
