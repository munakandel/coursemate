// Step 2: embed the demo chunks with the same model and settings the browser uses
// (Transformers.js, bge-small, 8-bit), and write frontend/public/demo/index.json.
//   npm i --no-save @huggingface/transformers@3.8.1 && node deploy/embed_demo.mjs
import { pipeline } from '@huggingface/transformers'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const data = JSON.parse(fs.readFileSync(path.join(root, 'deploy/.build/demo_chunks.json'), 'utf8'))
const extractor = await pipeline('feature-extraction', 'Xenova/bge-small-en-v1.5', { dtype: 'q8' })
for (const file of data.files) {
  const texts = file.chunks.map((c) => c.text)
  for (let i = 0; i < texts.length; i += 16) {
    const vectors = (await extractor(texts.slice(i, i + 16), { pooling: 'cls', normalize: true })).tolist()
    vectors.forEach((v, j) => { file.chunks[i + j].embedding = v.map((x) => Math.round(x * 1e5) / 1e5) })
  }
  console.log(`${file.filename}: embedded ${texts.length} chunks`)
}
const out = path.join(root, 'frontend/public/demo/index.json')
fs.mkdirSync(path.dirname(out), { recursive: true })
fs.writeFileSync(out, JSON.stringify(data))
console.log('wrote', out)
