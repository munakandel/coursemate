// The language model that writes explanations and flashcards: WebLLM on the GPU, in a worker.
import { CDN, LLM_CONTEXT_WINDOW, LLM_TEMPERATURE } from './config.js'
import { progress } from './progress.js'

export class GenerationError extends Error {}

let engine = null, loadedModel = null, loading = null

export const hasWebGPU = () => typeof navigator !== 'undefined' && 'gpu' in navigator

async function getEngine(model) {
  if (engine && loadedModel === model) return engine
  if (loading) await loading.catch(() => {})
  if (engine && loadedModel === model) return engine
  if (!hasWebGPU()) {
    throw new GenerationError('This browser can’t run the language model: it needs WebGPU. Open CourseMate in a recent ' +
      'Chrome or Edge on a computer (or Safari 26 on a Mac), or run CourseMate locally with Ollama.')
  }
  loading = (async () => {
    const webllm = await import(/* @vite-ignore */ CDN.webllm)
    const report = (r) => progress.model(r.progress, r.text)
    if (engine) { await engine.reload(model, { context_window_size: LLM_CONTEXT_WINDOW }); }
    else {
      engine = await webllm.CreateWebWorkerMLCEngine(
        new Worker(new URL('./llm.worker.js', import.meta.url), { type: 'module' }), model,
        { initProgressCallback: report }, { context_window_size: LLM_CONTEXT_WINDOW })
    }
    loadedModel = model
    progress.done('model')
  })()
  try { await loading } catch (e) {
    progress.done('model'); engine = null; loadedModel = null
    throw new GenerationError(`The model could not start in this browser (${e.message || e}). Try the smaller Qwen 2.5 1.5B model, or close other tabs to free graphics memory.`)
  } finally { loading = null }
  return engine
}

// One chat turn. `schema` asks the model for JSON in that shape.
export async function chat(prompt, { model, temperature = LLM_TEMPERATURE, maxTokens = 1024, schema = null } = {}) {
  if (window.__coursemateTestChat) return window.__coursemateTestChat(prompt, { schema })   // tests only
  const e = await getEngine(model)
  try {
    const reply = await e.chat.completions.create({
      messages: [{ role: 'user', content: prompt }],
      temperature, max_tokens: maxTokens,
      ...(schema ? { response_format: { type: 'json_object', schema: JSON.stringify(schema) } } : {}),
    })
    return reply.choices[0].message.content || ''
  } catch (err) {
    throw new GenerationError(`The model stopped with an error: ${err.message || err}`)
  }
}
