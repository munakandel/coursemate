import { useEffect, useRef, useState } from 'react'
import {
  addWebpage, attachFile, deleteFile, detachFile, getFiles, getGoogleStatus, importGoogleFile, uploadFile,
} from '../lib/api'
import { pickDriveFile } from '../lib/googlePicker'

const localId = () => 'tmp_' + Math.random().toString(36).slice(2)

// The library of sources and which of them the open chat uses.
// `notify(text, kind)` shows a popup for upload problems and notes.
export default function useLibrary(chats, notify) {
  const [files, setFiles] = useState([])
  const [loading, setLoading] = useState(true)       // until the file list has arrived
  const [attachedIds, setAttachedIds] = useState([])
  const [googleStatus, setGoogleStatus] = useState({ configured: false, missing: [] })

  useEffect(() => {
    Promise.all([getFiles(), getGoogleStatus()])
      .then(([fileData, google]) => { setFiles(fileData.files); setGoogleStatus(google) })
      .catch(chats.sayError)
      .finally(() => setLoading(false))
  }, [])
  // While a chat is opening (detail is null) nothing shows as attached.
  useEffect(() => { setAttachedIds(chats.detail ? chats.detail.attached_file_ids : []) }, [chats.detail])
  const saving = useRef(Promise.resolve())           // the attach/detach queue
  const uploads = useRef(Promise.resolve())          // uploads run one at a time, in drop order

  // Shared by uploads, webpages and Drive: show a placeholder row while the backend
  // reads the source, then swap in the saved file (attached to the chat it was added in).
  // A queued upload passes its own placeholder (`tempId`) and the chat it was dropped in.
  const addSource = async (label, status, send, describeError, queued = {}) => {
    const conversationId = queued.conversationId || chats.activeRef.current
    if (!conversationId) return false
    const tempId = queued.tempId || localId()
    const placeholder = { file_id: tempId, filename: label, status, chunks: 0 }
    setFiles((items) => queued.tempId
      ? items.map((item) => item.file_id === tempId ? placeholder : item)
      : [...items, placeholder])
    try {
      const saved = await send(conversationId)
      // The same file already in the library comes back as that file: drop the placeholder.
      setFiles((items) => items.some((item) => item.file_id === saved.file_id)
        ? items.filter((item) => item.file_id !== tempId)
        : items.map((item) => item.file_id === tempId ? saved : item))
      if (chats.isActive(conversationId)) {
        setAttachedIds((ids) => ids.includes(saved.file_id) ? ids : [...ids, saved.file_id])
      }
      if (saved.already_in_library) {
        notify(`${saved.filename} is already in your library, so it was added to this conversation.`, 'info')
      }
      return true
    } catch (error) {
      setFiles((items) => items.filter((item) => item.file_id !== tempId))
      notify(describeError(error))
      return false
    }
  }

  // Every dropped file shows up at once as "Waiting…", then uploads in turn.
  const upload = (file) => {
    const conversationId = chats.activeRef.current
    if (!conversationId) return
    const tempId = localId()
    setFiles((items) => [...items, { file_id: tempId, filename: file.name, status: 'waiting', chunks: 0 }])
    uploads.current = uploads.current.then(() => addSource(file.name, 'uploading',
      (cid) => uploadFile(file, cid),
      (e) => (e.message.includes(file.name) ? e.message : `${file.name}: ${e.message}`), { tempId, conversationId }))
  }

  // Returns true on success so the panel can clear (or keep) the pasted link.
  const addLink = (url) => addSource(url, 'fetching', (cid) => addWebpage(url, cid),
    (e) => `Could not add ${url}: ${e.message}`)

  // Google's picker runs in the browser; the backend only downloads the chosen file.
  const pickFromDrive = async () => {
    const picked = await pickDriveFile(googleStatus)
    if (!picked) return                                  // cancelled
    await addSource(picked.name, 'fetching', (cid) => importGoogleFile(cid, picked.id, picked.token),
      (e) => `Drive import failed: ${e.message}`)
  }

  // Returns true once deleted, so the deck can unlink that file's cards.
  const remove = async (file) => {
    if (!window.confirm(`Delete ${file.filename} from CourseMate?`)) return false
    try {
      await deleteFile(file.file_id)
      setFiles((items) => items.filter((item) => item.file_id !== file.file_id))
      setAttachedIds((ids) => ids.filter((id) => id !== file.file_id))
      return true
    } catch (error) {
      chats.sayError(error)
      return false
    }
  }

  // Each click sends just that file's change, and the requests go one at a time in
  // click order, so quick on/off clicks reach the backend in the order they were made.
  // A failure undoes only its own click.
  const toggle = (fileId) => {
    const conversationId = chats.activeRef.current
    if (!conversationId || chats.opening) return
    const attach = !attachedIds.includes(fileId)
    const add = (ids) => ids.includes(fileId) ? ids : [...ids, fileId]
    const drop = (ids) => ids.filter((id) => id !== fileId)
    setAttachedIds(attach ? add : drop)
    saving.current = saving.current
      .then(() => (attach ? attachFile : detachFile)(conversationId, fileId))
      .catch((error) => {
        if (!chats.isActive(conversationId)) return
        setAttachedIds(attach ? drop : add)
        chats.sayError(error)
      })
  }

  return { files, loading, attachedIds, googleStatus, upload, addLink, pickFromDrive, remove, toggle }
}
