# CourseMate API Contract (v1)

Agreed in Stage 1 so the backend and frontend can be built in parallel.
Base URL during development: `http://localhost:8000`
Change this file only after the whole team agrees.

---

## 1. Upload a file

`POST /upload` (multipart form, field name `file`; accepts `.pdf` and `.pptx` only)

Success `200`:
```json
{
  "file_id": "f_3a9c",
  "filename": "Lecture3_Search.pptx",
  "status": "ready",
  "chunks": 42
}
```

Error `400`:
```json
{ "error": "Only PDF and PPTX files are supported." }
```

---

## 2. List uploaded files

`GET /files`

```json
{
  "files": [
    { "file_id": "f_3a9c", "filename": "Lecture3_Search.pptx", "status": "ready", "chunks": 42 },
    { "file_id": "f_7b21", "filename": "Chapter4_Heuristics.pdf", "status": "ready", "chunks": 18 }
  ]
}
```

`status` is one of: `"indexing"`, `"ready"`, `"error"`.

---

## 3. Delete a file

`DELETE /files/{file_id}`

```json
{ "deleted": "f_3a9c" }
```

Also removes that file's chunks from the vector database.

---

## 4. Ask a question

`POST /ask`

Request:
```json
{ "question": "What is A* search?" }
```

### 4a. Answer found in the uploaded content
```json
{
  "answerable": true,
  "question": "What is A* search?",
  "cards": [
    {
      "id": "c_001",
      "title": "What A* does",
      "content": "A* is a best-first search that finds the lowest-cost path from start to goal.",
      "source": "Lecture3_Search.pptx, slide 12"
    },
    {
      "id": "c_002",
      "title": "The A* formula",
      "content": "A* ranks nodes by f(n) = g(n) + h(n): cost so far plus estimated cost to the goal.",
      "source": "Lecture3_Search.pptx, slide 13"
    }
  ]
}
```

Rules:
- 2 to 5 cards per question.
- Each card: one idea, `content` at most 60 words.
- `source` is always `"<filename>, slide N"` or `"<filename>, page N"`.
- Card `id`s are unique across the whole session.

### 4b. Answer NOT in the uploaded content
```json
{
  "answerable": false,
  "question": "What is blockchain?",
  "message": "I can't give an answer. You need to upload content related to this question."
}
```

The frontend shows `message` in the chat and creates no cards.
The message text must stay exactly as written above.

---

## Frontend-only card state (not sent to the backend)

The frontend adds two fields when it stores a card:
```json
{ "...card fields...", "question": "What is A* search?", "status": "unread" }
```
`status` is `"unread"` or `"done"` (crossed off).
