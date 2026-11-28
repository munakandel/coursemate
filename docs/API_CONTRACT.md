# CourseMate API Contract (v2)

Base URL during development: `http://localhost:8000`.

## Conversations and history

- `GET /conversations` lists conversations with message and card counts.
- `POST /conversations` with `{"title":"New conversation"}` creates one.
- `GET /conversations/{id}` returns conversation metadata, `attached_file_ids`, `messages`, and `cards`.
- `PATCH /conversations/{id}` updates `title`.
- `DELETE /conversations/{id}` deletes the chat with its messages and cards; files stay in the library.
- `PUT /conversations/{id}/files` with `{"file_ids":["f_123"]}` replaces the attached-file set.

Messages and cards are stored in `backend/data/coursemate.db`.

## Files

`POST /upload` accepts multipart fields `file` and `conversation_id` (both required). PDF and PPTX are supported. The returned object contains `file_id`, `filename`, `status`, and `chunks`. If no text can be extracted the response is `400 {"detail": "..."}` and nothing is stored.

`POST /webpages` with `{"url":"https://…","conversation_id":"conv_123"}` fetches one page, indexes its readable text split at headings, and attaches it to the conversation. The file record has `origin: "web"` and the page URL in `external_id`. A URL serving a PDF is indexed as a PDF. Errors (bad URL, 404, unsupported content type, over 5 MB) return `400 {"detail": "..."}`.

- `GET /files` lists the local library.
- `DELETE /files/{file_id}` removes the file and its indexed chunks.

## Ask

`POST /ask` (`conversation_id` is required; cards are listed by `GET /conversations/{id}`):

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
  "request": "question",
  "requested": null,
  "label": "What makes an A* heuristic admissible?",
  "kind": "success",
  "cards": [
    {
      "id": "c_123",
      "front": "When is a heuristic admissible?",
      "back": "It never overestimates the true remaining cost.",
      "source": "Lecture.pdf, page 4",
      "source_url": null,
      "status": "unread",
      "message_id": "msg_abc",
      "label": "What makes an A* heuristic admissible?"
    }
  ]
}
```

Cards from a webpage source (or a PDF fetched from a link) carry the URL in `source_url`. Without relevant evidence in the attached sources, `answerable` is false.

If the local LLM (Ollama) is unreachable the response is `503 {"detail": "..."}`; the question and the error are still saved to the conversation.

`request` is how the message was understood: `question`, `topic_set` ("make 5 flashcards about X": only X is searched, `requested` is 5), `file_set` ("generate flashcards for these files") or `help` (answered without searching; `kind: "help"`). Refusals have `kind: "refusal"` and name the files searched.

Cards from one request share `message_id` (the reply that created them) and `label` (the set name).

`search_query` is the question or topic actually searched: follow-ups such as "Is it optimal?" are rewritten into a standalone question first.

Each card's `source` is always one of the retrieved evidence labels. The model cites evidence by block number and cards citing anything else are dropped.

## Flashcards

- `PATCH /flashcards/{id}` accepts `{"status":"done"}` or `{"status":"unread"}` (`unread` also restores a removed card).
- `DELETE /flashcards/{id}` removes one card: it is hidden but kept as `removed`, so later requests in the chat don't generate it again.
- `DELETE /conversations/{id}/flashcards` deletes all of the chat's cards, removed ones included (a fresh start).

## Models

- `GET /models` returns `{ollama_running, selected, default, models: [...]}`. Each model has `name`, `label`, `tier`, `speed`, `time`, `ram_gb`, `best_for`, `recommended`, `installed`, `broken` (listed by Ollama but its files are missing) and `pull` (the `ollama pull` command when not installed).
- `PUT /models/selected` with `{"name":"qwen2.5:7b"}` saves the model for this machine; `400` if it isn't installed. `/ask` replies include the `model` used.

## Google Drive

The browser runs Google's sign-in and picker (scope `drive.file`); the backend only downloads the picked file.

- `GET /google/status` returns `{configured, missing, client_id, api_key, app_id, scope, mime_types}`: everything the picker needs (all public by design; the client secret is never sent), or what setup is missing.
- `POST /google/import` with `{"conversation_id":"conv_123","file_id":"google-id","access_token":"ya29..."}` downloads (or exports Docs/Slides to PDF/PPTX) and indexes the file. `400` with a reason if Google refuses or the type is unsupported.
