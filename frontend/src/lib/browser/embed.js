// Embeddings from the worker, one request at a time.
import { progress } from './progress.js'

let worker = null, nextId = 1
const pending = new Map()

function getWorker() {
  if (worker) return worker
  worker = new Worker(new URL('./embed.worker.js', import.meta.url), { type: 'module' })
  worker.onmessage = ({ data }) => {
    if (data.type === 'progress') progress.file('search', data.file, data.loaded, data.total, 'Downloading the search model')
    else if (data.type === 'step') progress.step('Reading your file', data.done, data.total)
    else if (data.type === 'result' || data.type === 'error') {
      const p = pending.get(data.id); pending.delete(data.id)
      progress.done('search')
      if (data.type === 'result') p.resolve(data.vectors.map((v) => Float32Array.from(v)))
      else p.reject(new Error('The search model could not run in this browser: ' + data.message))
    }
  }
  return worker
}

export function embed(texts) {
  if (window.__coursemateTestEmbed) return window.__coursemateTestEmbed(texts)   // tests only
  return new Promise((resolve, reject) => {
    const id = nextId++
    pending.set(id, { resolve, reject })
    getWorker().postMessage({ id, texts })
  })
}
