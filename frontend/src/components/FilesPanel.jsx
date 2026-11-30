import { useEffect, useRef, useState } from 'react'

const STATUS_LABEL = {
  waiting: 'Waiting…', indexing: 'Indexing…', ready: 'Ready', error: 'Error', uploading: 'Uploading…',
  fetching: 'Fetching…',
}
const countLabel = (count, noun) => `${count ?? 0} ${noun}${count === 1 ? '' : 's'}`

// Badge text: WEB for pasted pages (a linked PDF still says PDF), else the extension.
const fileKind = (file) => {
  const ext = file.filename.split('.').pop().toLowerCase()
  if (ext === 'pdf' || ext === 'pptx') return ext.toUpperCase()
  return file.origin === 'web' || file.status === 'fetching' ? 'WEB' : ext.toUpperCase()
}

export default function FilesPanel({
  conversations, activeId, onSelectConversation, onNewConversation, onDeleteConversation,
  files, filesLoading, attachedIds, opening, onToggleFile, onUpload, onDelete, onAddWebpage,
  googleStatus, onDrivePick, drawerOpen, onCloseDrawer,
}) {
  const inputRef = useRef(null)
  const closeRef = useRef(null)
  // Opened as a drawer: move focus into it, so keyboard users land in the library.
  useEffect(() => { if (drawerOpen) closeRef.current?.focus() }, [drawerOpen])
  const [dragging, setDragging] = useState(false)
  const [pageUrl, setPageUrl] = useState('')
  // Nothing can be added until the library has loaded (a duplicate couldn't be spotted).
  const handleFiles = (list) => { if (!filesLoading) Array.from(list).forEach(onUpload) }
  const openPicker = () => { if (!filesLoading) inputRef.current.click() }
  const submitWebpage = async (event) => {
    event.preventDefault()
    const url = pageUrl.trim()
    if (!url) return
    setPageUrl('')
    if (!(await onAddWebpage(url))) setPageUrl(url)   // keep the link so it can be fixed
  }

  return (
    <section className={`panel files-panel ${drawerOpen ? 'open' : ''}`} aria-label="Library">
      <button ref={closeRef} className="drawer-close" onClick={onCloseDrawer} aria-label="Close library">×</button>
      <div className="section-heading">
        <h2>Conversations</h2>
        <button className="small-btn" onClick={onNewConversation}>+ New</button>
      </div>
      <div className="conversation-list">
        {conversations.map((conversation) => (
          <div className="conversation-row" key={conversation.id}>
            <button
              className={`conversation-item ${activeId === conversation.id ? 'active' : ''}`}
              onClick={() => onSelectConversation(conversation.id)}
            >
              <span>{conversation.title}</span>
              <small>{countLabel(conversation.message_count, 'message')} · {countLabel(conversation.card_count, 'card')}</small>
            </button>
            <button
              className="conversation-delete"
              onClick={() => onDeleteConversation(conversation.id)}
              title="Delete this chat"
              aria-label={`Delete chat ${conversation.title}`}
            >
              ×
            </button>
          </div>
        ))}
      </div>

      <div className="section-heading files-heading">
        <h2>Context files</h2>
      </div>
      <div
        className={`dropzone ${dragging ? 'dragging' : ''} ${filesLoading ? 'disabled' : ''}`}
        onClick={openPicker}
        onDragOver={(event) => { event.preventDefault(); if (!filesLoading) setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault(); setDragging(false); handleFiles(event.dataTransfer.files)
        }}
        role="button"
        tabIndex={filesLoading ? -1 : 0}
        aria-disabled={filesLoading}
        onKeyDown={(event) => event.key === 'Enter' && openPicker()}
      >
        <span className="dropzone-icon">+</span>
        <span>Drop PDF or PPTX here</span>
        <small>Uploads attach to this conversation</small>
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.pptx"
          multiple
          hidden
          onChange={(event) => { handleFiles(event.target.files); event.target.value = '' }}
        />
      </div>

      <div className="drive-actions">
        <button className="drive-btn" disabled={!googleStatus.configured || filesLoading} onClick={onDrivePick}>
          Add from Google Drive
        </button>
        {googleStatus.configured ? (
          <small>You pick one file in Google’s window; CourseMate only gets that file.</small>
        ) : (
          <small>To enable: add {(googleStatus.missing || []).join(' and ') || 'the Google setup'}.</small>
        )}
      </div>

      <form className="webpage-form" onSubmit={submitWebpage}>
        <label htmlFor="webpage-url">Add a webpage</label>
        <div>
          <input
            id="webpage-url"
            type="url"
            value={pageUrl}
            onChange={(event) => setPageUrl(event.target.value)}
            placeholder="https://…"
          />
          <button disabled={!pageUrl.trim() || filesLoading}>Add</button>
        </div>
        <small>Its text becomes a source for this conversation; cards link back to it.</small>
      </form>

      {filesLoading ? (
        <div className="files-loading">
          <span className="spinner" aria-hidden="true" />
          Loading files…
        </div>
      ) : files.length === 0 ? (
        <p className="empty">No sources yet. Upload course files or paste a webpage link.</p>
      ) : (
        <ul className="file-list">
          {files.map((file) => (
            <li key={file.file_id} className="file-item">
              <input
                type="checkbox"
                aria-label={`Use ${file.filename} in this conversation`}
                checked={attachedIds.includes(file.file_id)}
                disabled={file.status !== 'ready' || opening}
                onChange={() => onToggleFile(file.file_id)}
              />
              <span className={`file-type ${fileKind(file).toLowerCase()}`}>{fileKind(file)}</span>
              <div className="file-info">
                {file.origin === 'web' && file.external_id ? (
                  <a className="file-name" href={file.external_id} target="_blank" rel="noreferrer"
                    title={file.external_id}>{file.filename}</a>
                ) : (
                  <span className="file-name" title={file.filename}>{file.filename}</span>
                )}
                <span className={`file-status ${file.status}`}>
                  {STATUS_LABEL[file.status] || file.status}
                  {file.status === 'ready' && ` · ${file.chunks} chunks`}
                </span>
              </div>
              {!['waiting', 'uploading', 'fetching'].includes(file.status) && (
                <button className="icon-btn" onClick={() => onDelete(file)} aria-label={`Delete ${file.filename}`}>
                  ×
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
