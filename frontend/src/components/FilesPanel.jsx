import { useRef, useState } from 'react'

const STATUS_LABEL = {
  indexing: 'Indexing…', ready: 'Ready', error: 'Error', uploading: 'Uploading…', fetching: 'Fetching…',
}

// Badge text: WEB for pasted pages (a linked PDF still says PDF), else the extension.
const fileKind = (file) => {
  const ext = file.filename.split('.').pop().toLowerCase()
  if (ext === 'pdf' || ext === 'pptx') return ext.toUpperCase()
  return file.origin === 'web' || file.status === 'fetching' ? 'WEB' : ext.toUpperCase()
}

export default function FilesPanel({
  conversations, activeId, onSelectConversation, onNewConversation, onDeleteConversation,
  files, attachedIds, onToggleFile, onUpload, onDelete, onAddWebpage,
  googleStatus, driveFiles, driveLoading, onGoogleConnect, onBrowseDrive, onDriveImport,
}) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [showDrive, setShowDrive] = useState(false)
  const [driveQuery, setDriveQuery] = useState('')
  const [pageUrl, setPageUrl] = useState('')
  const handleFiles = (list) => Array.from(list).forEach(onUpload)
  const submitWebpage = async (event) => {
    event.preventDefault()
    const url = pageUrl.trim()
    if (!url) return
    setPageUrl('')
    if (!(await onAddWebpage(url))) setPageUrl(url)   // keep the link so it can be fixed
  }

  return (
    <section className="panel files-panel">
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
              <small>{conversation.message_count || 0} messages · {conversation.card_count || 0} cards</small>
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
        className={`dropzone ${dragging ? 'dragging' : ''}`}
        onClick={() => inputRef.current.click()}
        onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault(); setDragging(false); handleFiles(event.dataTransfer.files)
        }}
        role="button"
        tabIndex={0}
        onKeyDown={(event) => event.key === 'Enter' && inputRef.current.click()}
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
        {googleStatus.connected ? (
          <button className="drive-btn" onClick={() => {
            setShowDrive(true); onBrowseDrive(driveQuery)
          }}>Add from Google Drive</button>
        ) : (
          <button className="drive-btn" disabled={!googleStatus.configured} onClick={onGoogleConnect}>
            Connect Google Drive
          </button>
        )}
        {!googleStatus.configured && <small>Add backend/client_secret.json to enable Drive.</small>}
      </div>

      {showDrive && googleStatus.connected && (
        <div className="drive-browser">
          <form onSubmit={(event) => { event.preventDefault(); onBrowseDrive(driveQuery) }}>
            <input value={driveQuery} onChange={(event) => setDriveQuery(event.target.value)} placeholder="Search Drive" />
            <button disabled={driveLoading}>Search</button>
          </form>
          <button className="drive-close" onClick={() => setShowDrive(false)} aria-label="Close Drive browser">×</button>
          <div className="drive-results">
            {driveLoading && <small>Loading…</small>}
            {!driveLoading && driveFiles.length === 0 && <small>No supported files found.</small>}
            {driveFiles.map((driveFile) => (
              <div className="drive-result" key={driveFile.id}>
                <span title={driveFile.name}>{driveFile.name}</span>
                <button disabled={driveLoading} onClick={() => onDriveImport(driveFile)}>Import</button>
              </div>
            ))}
          </div>
        </div>
      )}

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
          <button disabled={!pageUrl.trim()}>Add</button>
        </div>
        <small>Its text becomes a source for this conversation; cards link back to it.</small>
      </form>

      {files.length === 0 ? (
        <p className="empty">No sources yet. Upload course files or paste a webpage link.</p>
      ) : (
        <ul className="file-list">
          {files.map((file) => (
            <li key={file.file_id} className="file-item">
              <input
                type="checkbox"
                aria-label={`Use ${file.filename} in this conversation`}
                checked={attachedIds.includes(file.file_id)}
                disabled={file.status !== 'ready'}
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
              {file.status !== 'uploading' && file.status !== 'fetching' && (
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
