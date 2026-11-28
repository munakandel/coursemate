// Google Drive import with Google's own picker. Everything Google-specific happens
// here, in the browser:
//   1. Google Identity Services asks the student to sign in to THEIR Google account and
//      approve "see and download only the files you choose" (scope drive.file).
//   2. The Google Picker lets them choose one file.
//   3. We return the file id and the short-lived access token; the backend downloads
//      that one file with it. Nothing is stored, and the app can't see the rest of Drive.

const scripts = {}
function loadScript(src) {
  scripts[src] ??= new Promise((resolve, reject) => {
    const el = document.createElement('script')
    el.src = src
    el.async = true
    el.onload = resolve
    el.onerror = () => { delete scripts[src]; reject(new Error(`Could not load ${src}. Are you online?`)) }
    document.head.appendChild(el)
  })
  return scripts[src]
}

async function loadGoogle() {
  await Promise.all([
    loadScript('https://accounts.google.com/gsi/client'),
    loadScript('https://apis.google.com/js/api.js'),
  ])
  await new Promise((resolve) => window.gapi.load('picker', resolve))
}

let cached = null   // { token, expires } so a second import doesn't ask again

function getToken(config) {
  if (cached && cached.expires > Date.now() + 60_000) return Promise.resolve(cached.token)
  return new Promise((resolve, reject) => {
    const client = window.google.accounts.oauth2.initTokenClient({
      client_id: config.client_id,
      scope: config.scope,
      callback: (response) => {
        if (response.error) {
          reject(new Error(response.error === 'access_denied'
            ? 'Google access was not granted.' : `Google sign-in failed: ${response.error}`))
          return
        }
        cached = { token: response.access_token, expires: Date.now() + Number(response.expires_in || 0) * 1000 }
        resolve(cached.token)
      },
      error_callback: (error) => reject(new Error(
        error?.type === 'popup_closed' ? 'The Google sign-in window was closed.'
          : 'Google sign-in could not open. Allow pop-ups for this site and try again.')),
    })
    client.requestAccessToken({ prompt: cached ? '' : 'consent' })
  })
}

function showPicker(config, token) {
  const { picker } = window.google
  return new Promise((resolve) => {
    const view = new picker.DocsView(picker.ViewId.DOCS)
      .setMimeTypes(config.mime_types.join(','))
      .setIncludeFolders(true)
      .setSelectFolderEnabled(false)
    new picker.PickerBuilder()
      .addView(view)
      .setOAuthToken(token)
      .setDeveloperKey(config.api_key)
      .setAppId(config.app_id)
      .setTitle('Choose a PDF, PowerPoint, Google Doc or Google Slides file')
      .setCallback((data) => {
        if (data.action === picker.Action.PICKED) {
          const doc = data.docs[0]
          resolve({ id: doc.id, name: doc.name })
        } else if (data.action === picker.Action.CANCEL) {
          resolve(null)
        }
      })
      .build()
      .setVisible(true)
  })
}

// Resolves to { id, name, token } for the chosen file, or null if the student cancelled.
export async function pickDriveFile(config) {
  await loadGoogle()
  const token = await getToken(config)
  const file = await showPicker(config, token)
  return file && { ...file, token }
}
