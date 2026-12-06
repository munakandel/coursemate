// Runs the bge-small embedding model off the main thread (Transformers.js).
import { CDN, EMBED_MODEL } from './config.js'

let extractor = null
async function load() {
  if (extractor) return extractor
  const { pipeline, env } = await import(/* @vite-ignore */ CDN.transformers)
  env.allowLocalModels = false
  extractor = await pipeline('feature-extraction', EMBED_MODEL, {
    dtype: 'q8',
    progress_callback: (p) => { if (p.status === 'progress') self.postMessage({ type: 'progress', file: p.file, loaded: p.loaded, total: p.total }) },
  })
  return extractor
}

self.onmessage = async ({ data }) => {
  try {
    const model = await load()
    const out = []
    for (let i = 0; i < data.texts.length; i += 16) {          // small batches keep memory low
      const t = await model(data.texts.slice(i, i + 16), { pooling: 'cls', normalize: true })
      out.push(...t.tolist())
      self.postMessage({ type: 'step', done: Math.min(i + 16, data.texts.length), total: data.texts.length })
    }
    self.postMessage({ type: 'result', id: data.id, vectors: out })
  } catch (e) {
    self.postMessage({ type: 'error', id: data.id, message: String(e && e.message || e) })
  }
}
