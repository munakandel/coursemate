import { useEffect, useState } from 'react'
import {
  addWebpage, deleteFile, getFiles, getGoogleStatus, importGoogleFile, setConversationFiles, uploadFile,
} from '../lib/api'
import { pickDriveFile } from '../lib/googlePicker'

const localId = () => 'tmp_' + Math.random().toString(36).slice(2)

// The library of sources and which of them the open chat uses.
export default function useLibrary(chats) {
  const [files, setFiles] = useState([])
  const [attachedIds, setAttachedIds] = useState([])
  const [googleStatus, setGoogleStatus] = useState({ configured: false, missing: [] })

  useEffect(() => {
    Promise.all([getFiles(), getGoogleStatus()])
      .then(([fileData, google]) => { setFiles(fileData.files); setGoogleStatus(google) })
      .catch(chats.sayError)
  }, [])
  useEffect(() => { if (chats.detail) setAttachedIds(chats.detail.attached_file_ids) }, [chats.detail])

  // Shared by uploads, webpages and Drive: show a placeholder row while the backend
  // reads the source, then swap in the saved file (attached to the chat it was added in).
  const addSource = async (label, status, send, describeError) => {
    const conversationId = chats.activeRef.current
    if (!conversationId) return false
    const tempId = localId()
    setFiles((items) => [...items, { file_id: tempId, filename: label, status, chunks: 0 }])
    try {
      const saved = await send(conversationId)
      setFiles((items) => items.map((item) => item.file_id === tempId ? saved : item))
      if (chats.isActive(conversationId)) setAttachedIds((ids) => [...ids, saved.file_id])
      return true
    } catch (error) {
      setFiles((items) => items.filter((item) => item.file_id !== tempId))
      if (chats.isActive(conversationId)) chats.say('assistant', describeError(error), 'error')
      return false
    }
  }

  const upload = (file) => addSource(file.name, 'uploading', (cid) => uploadFile(file, cid),
    (e) => `Upload failed for ${file.name}: ${e.message}`)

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

  const remove = async (file) => {
    if (!window.confirm(`Delete ${file.filename} from CourseMate?`)) return
    try {
      await deleteFile(file.file_id)
      setFiles((items) => items.filter((item) => item.file_id !== file.file_id))
      setAttachedIds((ids) => ids.filter((id) => id !== file.file_id))
    } catch (error) {
      chats.sayError(error)
    }
  }

  const toggle = async (fileId) => {
    const previous = attachedIds
    const next = previous.includes(fileId) ? previous.filter((id) => id !== fileId) : [...previous, fileId]
    setAttachedIds(next)
    try {
      await setConversationFiles(chats.activeId, next)
    } catch (error) {
      setAttachedIds(previous)
      chats.sayError(error)
    }
  }

  return { files, attachedIds, googleStatus, upload, addLink, pickFromDrive, remove, toggle }
}
