// PDF/PPTX -> text per page/slide -> clean -> chunks. Port of backend/coursemate/rag/ingest.py.
// (The backend also repairs broken "fi"/"fl" ligatures with a word list; that step is skipped here.)
import { CDN, CHUNK_OVERLAP, CHUNK_WORDS, MIN_CHUNK_WORDS } from './config.js'

let pdfjs = null
async function getPdfjs() {
  if (pdfjs) return pdfjs
  pdfjs = await import(/* @vite-ignore */ CDN.pdfjs)
  // A cross-origin worker script can't be started directly: start a same-origin module
  // worker that imports it.
  const blob = new Blob([`import "${CDN.pdfWorker}";`], { type: 'text/javascript' })
  pdfjs.GlobalWorkerOptions.workerPort = new Worker(URL.createObjectURL(blob), { type: 'module' })
  return pdfjs
}

export async function extractPdf(buffer) {
  const lib = await getPdfjs()
  const task = lib.getDocument({ data: new Uint8Array(buffer) })
  const doc = await task.promise
  const items = []
  for (let i = 1; i <= doc.numPages; i++) {
    const page = await doc.getPage(i)
    const content = await page.getTextContent()
    let text = ''
    for (const item of content.items) {
      if (!('str' in item)) continue
      text += item.str
      if (item.hasEOL) text += '\n'
      else if (item.str && !item.str.endsWith(' ')) text += ' '
    }
    items.push({ text, location: `page ${i}`, num: i })
  }
  await task.destroy()
  return items
}

const xmlText = (xml) => {
  // One line per paragraph (<a:p>), the text runs (<a:t>) inside it joined.
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  const ns = 'http://schemas.openxmlformats.org/drawingml/2006/main'
  return Array.from(doc.getElementsByTagNameNS(ns, 'p'))
    .map((p) => Array.from(p.getElementsByTagNameNS(ns, 't')).map((t) => t.textContent).join(''))
    .filter((line) => line.trim()).join('\n')
}

export async function extractPptx(buffer) {
  const { default: JSZip } = await import(/* @vite-ignore */ CDN.jszip)
  const zip = await JSZip.loadAsync(buffer)
  const slideNames = Object.keys(zip.files).filter((n) => /^ppt\/slides\/slide\d+\.xml$/.test(n))
    .sort((a, b) => parseInt(a.match(/\d+/g).pop(), 10) - parseInt(b.match(/\d+/g).pop(), 10))
  const items = []
  for (const [index, name] of slideNames.entries()) {
    const texts = [xmlText(await zip.file(name).async('string'))]
    const rels = zip.file(name.replace('slides/', 'slides/_rels/') + '.rels')
    if (rels) {                                   // speaker notes, like the backend
      const target = (await rels.async('string')).match(/Target="\.\.\/notesSlides\/(notesSlide\d+\.xml)"/)
      const notesFile = target && zip.file('ppt/notesSlides/' + target[1])
      if (notesFile) {
        const notes = xmlText(await notesFile.async('string'))
          .split('\n').filter((l) => !/^\d+$/.test(l.trim())).join('\n')   // drop the slide-number placeholder
        if (notes.trim()) texts.push('Notes: ' + notes)
      }
    }
    items.push({ text: texts.filter(Boolean).join('\n'), location: `slide ${index + 1}`, num: index + 1 })
  }
  return items
}

const LOOKALIKES = { '∗': '*', '⁎': '*', '′': "'", '’': "'", '‘': "'", '“': '"', '”': '"', '−': '-', '‐': '-', '‑': '-' }

export function cleanText(text) {
  text = text.replace(/[∗⁎′’‘“”−‐‑]/g, (c) => LOOKALIKES[c])
  text = text.replace(/(\w\*)(?=[A-Za-z])/g, '$1 ')
  text = text.replace(/­/g, '')
  text = text.replace(/-\n(\w)/g, '$1')
  text = text.replace(/[ \t]+/g, ' ')
  text = text.replace(/\n\s*\n+/g, '\n')
  return text.trim()
}

export function removeRepeatedLines(items, minShare = 0.5) {
  if (items.length < 4) return items
  const key = (line) => line.trim().replace(/\d+/g, '#')
  const counts = new Map()
  for (const it of items) {
    for (const k of new Set(it.text.split('\n').filter((l) => l.trim()).map(key))) counts.set(k, (counts.get(k) || 0) + 1)
  }
  const repeated = new Set([...counts].filter(([k, c]) => c / items.length > minShare && k.length < 80).map(([k]) => k))
  for (const it of items) {
    it.text = it.text.split('\n').filter((l) => !repeated.has(key(l)) && !/^\d+$/.test(l.trim())).join('\n')
  }
  return items
}

const PAGE_REF = /(?:\.{2,}|\s)\d{1,4}$/

export function isTableOfContents(text, minShare = 0.6) {
  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean)
  if (lines.length && /^(table of )?contents\b/i.test(lines[0])) return true
  return lines.length >= 4 && lines.filter((l) => PAGE_REF.test(l)).length / lines.length >= minShare
}

export function asksOnly(text, minShare = 0.6) {
  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean).slice(1)
  const sentences = lines.join(' ').split(/(?<=[.?!])\s+/).filter((s) => s.trim())
  return sentences.length >= 2 && sentences.filter((s) => s.endsWith('?')).length / sentences.length >= minShare
}

export const lowValue = (text) => asksOnly(text) || isTableOfContents(text)

export function splitWords(text, size, overlap) {
  const words = text.split(/\s+/).filter(Boolean)
  if (words.length <= size) return [text]
  const chunks = []
  let start = 0
  while (start < words.length) {
    chunks.push(words.slice(start, start + size).join(' '))
    if (start + size >= words.length) break
    start += size - overlap
  }
  return chunks
}

export function chunksFromItems(items, name) {
  for (const it of items) it.text = cleanText(it.text)
  items = removeRepeatedLines(items)
  const chunks = []
  for (const it of items) {
    const text = it.text.trim()
    if (text.split(/\s+/).filter(Boolean).length < MIN_CHUNK_WORDS) continue
    splitWords(text, CHUNK_WORDS, CHUNK_OVERLAP).forEach((piece, part) => {
      chunks.push({ text: piece, filename: name, location: it.location, num: it.num, part,
        source: `${name}, ${it.location}`, low_value: lowValue(piece) })
    })
  }
  return chunks
}

export async function makeChunks(file) {
  const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
  const buffer = await file.arrayBuffer()
  let items
  if (ext === '.pdf') items = await extractPdf(buffer)
  else if (ext === '.pptx') items = await extractPptx(buffer)
  else throw new Error('Only PDF and PPTX files are supported.')
  return chunksFromItems(items, file.name)
}
