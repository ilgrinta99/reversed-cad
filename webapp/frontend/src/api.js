// Unico punto che parla con il backend.

async function req(path, options = {}) {
  const res = await fetch(`/api${path}`, options)
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = leggibile((await res.json()).detail) ?? detail
    } catch {
      /* corpo non JSON: resta statusText */
    }
    throw new Error(detail)
  }
  return res.status === 204 ? null : res.json()
}

// Un campo che non va bene arriva come elenco di errori in inglese: qui diventa una frase.
function leggibile(detail) {
  if (!Array.isArray(detail)) return detail
  const lungo = detail.find((d) => d.type === 'string_too_long')
  if (lungo) return `un testo è troppo lungo, al massimo ${lungo.ctx?.max_length} caratteri`
  return 'uno dei dati scritti non è valido'
}

const json = (body) => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  health: () => req('/health'),

  // Nessun pezzo da indicare: il backend usa la pipeline che misura la mesh.
  createRun: (mesh, references, title) => {
    const form = new FormData()
    form.append('title', title ?? '')
    form.append('mesh', mesh)
    for (const ref of references) form.append('references', ref)
    return req('/runs', { method: 'POST', body: form })
  },

  listRuns: () => req('/runs'),
  getRun: (id) => req(`/runs/${id}`),
  forkRun: (id) => req(`/runs/${id}/fork`, { method: 'POST' }),
  readiness: (id) => req(`/runs/${id}/readiness`),
  summary: (id) => req(`/runs/${id}/summary`),
  dimensions: (id) => req(`/runs/${id}/dimensions`),
  decisions: (id) => req(`/runs/${id}/decisions`),

  acceptMeasured: (runId, dimId) =>
    req(`/runs/${runId}/dimensions/${dimId}/accept-measured`, { method: 'POST' }),
  approve: (runId, dimId, value, rationale) =>
    req(`/runs/${runId}/dimensions/${dimId}/approve`, json({ value, rationale })),
  resolveDecision: (runId, decisionId, optionId, rationale) =>
    req(`/runs/${runId}/decisions/${decisionId}`, json({ option_id: optionId, rationale })),

  startJob: (runId, kind) => req(`/runs/${runId}/jobs/${kind}`, { method: 'POST' }),
  getJob: (jobId) => req(`/jobs/${jobId}`),
  runJobs: (runId) => req(`/runs/${runId}/jobs`),
  artifacts: (runId) => req(`/runs/${runId}/artifacts`),

  cartiglio: (id) => req(`/runs/${id}/cartiglio`),
  salvaCartiglio: (id, voci) => req(`/runs/${id}/cartiglio`, { ...json(voci), method: 'PUT' }),

  artifactUrl: (runId, path, { nome, v } = {}) => {
    const q = new URLSearchParams()
    if (nome) q.set('nome', nome)
    if (v) q.set('v', v)
    return `/api/runs/${runId}/artifacts/${path}${q.size ? `?${q}` : ''}`
  },
  artifactText: (runId, path, v = '') =>
    fetch(`/api/runs/${runId}/artifacts/${path}?v=${v}`).then((r) => {
      if (!r.ok) throw new Error(`artefatto non disponibile: ${path}`)
      return r.text()
    }),
  artifactJson: (runId, path) =>
    fetch(`/api/runs/${runId}/artifacts/${path}`).then((r) => {
      if (!r.ok) throw new Error(`artefatto non disponibile: ${path}`)
      return r.json()
    }),
}

// Log di un job in streaming. `onLine` per ogni riga, `onDone` a job concluso.
export function streamJob(jobId, onLine, onDone) {
  const source = new EventSource(`/api/jobs/${jobId}/stream`)
  source.addEventListener('log', (e) => onLine(JSON.parse(e.data).line))
  source.addEventListener('state', (e) => {
    source.close()
    onDone(JSON.parse(e.data))
  })
  source.onerror = () => source.close()
  return () => source.close()
}

// Un job dall'inizio alla fine: risolve con l'esito, o rifiuta con il suo errore.
// Se lo stream cade si torna a chiedere: il lavoro sul server va avanti comunque.
export async function eseguiJob(runId, kind, onLine = () => {}) {
  const { id } = await api.startJob(runId, kind)
  const chiudi = streamJob(id, onLine, () => {})
  try {
    for (;;) {
      const job = await api.getJob(id)
      if (job.state === 'succeeded') return job
      if (job.state === 'failed') throw new Error(job.error || 'errore senza spiegazione')
      await new Promise((ok) => setTimeout(ok, 400))
    }
  } finally { chiudi() }
}
