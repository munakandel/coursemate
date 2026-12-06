// A small status bar at the bottom of the page while models download or files are read.
// Kept outside React so the app's components need no changes.
let bar = null
const files = {}

function el() {
  if (bar) return bar
  bar = document.createElement('div')
  bar.setAttribute('role', 'status')
  bar.style.cssText = 'position:fixed;left:50%;bottom:16px;transform:translateX(-50%);z-index:9999;width:min(520px,calc(100% - 24px));' +
    'background:#1f2430;color:#fff;border-radius:12px;padding:10px 14px;font:500 14px/1.4 system-ui,sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.25);display:none'
  bar.innerHTML = '<div class="cm-text"></div><div style="height:6px;background:rgba(255,255,255,.2);border-radius:3px;margin-top:8px;overflow:hidden"><i style="display:block;height:100%;width:0;background:#7dd3c0;transition:width .2s"></i></div>'
  document.body.appendChild(bar)
  return bar
}
function show(text, fraction) {
  const b = el()
  b.style.display = 'block'
  b.querySelector('.cm-text').textContent = text
  b.querySelector('i').style.width = Math.max(0, Math.min(1, fraction)) * 100 + '%'
}
let hideTimer = null
function hideSoon() { clearTimeout(hideTimer); hideTimer = setTimeout(() => { if (bar) bar.style.display = 'none' }, 400) }

export const progress = {
  file(group, name, loaded, total, label) {
    if (!total) return
    files[group + name] = [loaded, total]
    const [l, t] = Object.entries(files).filter(([k]) => k.startsWith(group)).reduce((a, [, [x, y]]) => [a[0] + x, a[1] + y], [0, 0])
    show(`${label}: ${(l / 1e6).toFixed(0)} of ${(t / 1e6).toFixed(0)} MB (first time only)`, l / t)
  },
  step(label, done, total) { if (total > 16) show(`${label}: ${done} of ${total} passages`, done / total) },
  model(fraction, text) {
    const first = /fetch|download|loading model from cache/i.test(text || '')
    show(first ? `Getting the language model ready: ${Math.round(fraction * 100)}% (downloads once, then it’s saved in your browser)` : 'Starting the language model…', fraction)
  },
  say(text) { show(text, 1) },
  done() { hideSoon() },
}
