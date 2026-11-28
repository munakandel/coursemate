import { useRef, useState } from 'react'

const STATUS_LABEL = { waiting: 'Waiting…', uploading: 'Uploading…', indexing: 'Indexing…', ready: 'Ready', error: 'Error' }
export default function FilesPanel({ files, loading, onUpload, onDelete }) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)

  // App.jsx queues the files and uploads them one at a time.
  const handleFiles = (list) => {
    if (loading) return                            // wait until the file list has loaded
    Array.from(list).forEach((f) => onUpload(f))
  }

  const openPicker = () => !loading && inputRef.current.click()

  return (
    <section className="panel files-panel">
      <h2>Course files</h2>

      <div
        className={`dropzone ${dragging ? 'dragging' : ''} ${loading ? 'disabled' : ''}`}
        onClick={openPicker}
        onDragOver={(e) => { e.preventDefault(); if (!loading) setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); handleFiles(e.dataTransfer.files) }}
        role="button"
        tabIndex={loading ? -1 : 0}
        aria-disabled={loading}
        onKeyDown={(e) => e.key === 'Enter' && openPicker()}
      >
        <span className="dropzone-icon">＋</span>
        <span>Drop PDF or PPTX here</span>
        <small>or click to choose</small>
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.pptx"
          multiple
          hidden
          onChange={(e) => { handleFiles(e.target.files); e.target.value = '' }}
        />
      </div>

      {loading ? (
        <div className="files-loading">
          <span className="spinner" aria-hidden="true" />
          Loading files…
        </div>
      ) : files.length === 0 ? (<p className="empty">No files yet. Upload course material to start asking questions.</p>
      ) : (
        <ul className="file-list">
          {files.map((f) => (
            <li key={f.file_id} className="file-item">
              <span className={`file-type ${f.filename.toLowerCase().endsWith('.pdf') ? 'pdf' : 'pptx'}`}>
                {f.filename.split('.').pop().toUpperCase()}
              </span>
              <div className="file-info">
                <span className="file-name" title={f.filename}>{f.filename}</span>
                <span className={`file-status ${f.status}`}>
                  {STATUS_LABEL[f.status] || f.status}
                  {f.status === 'ready' && ` · ${f.chunks} chunks`}
                </span>
              </div>
              {f.status !== 'uploading' && f.status !== 'waiting' && (
                <button className="icon-btn" onClick={() => onDelete(f)} aria-label={`Delete ${f.filename}`} title="Delete">
                  ✕
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
