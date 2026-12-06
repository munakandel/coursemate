// Hosts the WebLLM engine in a worker so the page stays responsive while it writes.
import { CDN } from './config.js'

let handlerPromise = null
self.onmessage = async (msg) => {
  if (!handlerPromise) {
    handlerPromise = import(/* @vite-ignore */ CDN.webllm).then(({ WebWorkerMLCEngineHandler }) => new WebWorkerMLCEngineHandler())
  }
  const handler = await handlerPromise
  handler.onmessage(msg)
}
