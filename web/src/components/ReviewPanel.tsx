import { useEffect, useState } from 'react'
import { api, type PersonalAccount, type ReviewRun, type CreditInfo } from '../api'
import { suggestTopic, topics } from './reviewTopics'

const control = 'w-full min-w-0 mt-1 p-2 rounded-lg border border-gray-700 bg-gray-950 text-gray-100'
const button = 'rounded-lg bg-emerald-700 hover:bg-emerald-600 px-3 py-2 text-white disabled:opacity-50'
const phases: Record<string, string> = {
  queued: 'En attente', coding: 'Développement', api: 'Relais API', testing: 'Tests',
  reviewing: 'Relecture Codex', approved: 'Approuvé', stopped: 'Arrêté',
  committing: 'Commit en cours', committed: 'Commit local créé',
}
const labels = ['Claude 1 · PSP et routage', 'Claude 2 · Shopify et CMS', 'Codex · Relecture']
const storageKey = 'cao.personal.roles.v1'
function savedRoles(): string[] {
  try {
    const values = JSON.parse(localStorage.getItem(storageKey) || '[]')
    if (Array.isArray(values) && values.length === 3 && values.every(v => typeof v === 'string')) return values
  } catch { /* Optional preferences */ }
  return ['', '', '']
}

export function ReviewPanel({ accounts, open }: {
  accounts: PersonalAccount[]
  open: (session: string, id: string, provider: string) => Promise<void>
}) {
  const [visible, show] = useState(false)
  const [roles, setRoles] = useState(savedRoles)
  const [jobs, setJobs] = useState<ReviewRun[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [task, setTask] = useState('')
  const [directory, setDirectory] = useState('')
  const [tests, setTests] = useState('')
  const [topic, setTopic] = useState('')
  const [resume, setResume] = useState('')
  const [credit, setCredit] = useState<CreditInfo>()
  const [slots, setSlots] = useState<string[]>([])
  const [budget, setBudget] = useState(2)
  const specialty = topic || suggestTopic(task)
  const [claude1, claude2, codex] = roles
  const writer = ['payments','routing'].includes(specialty) ? claude1 : claude2
  const options = (index: number) => accounts.filter(a => a.provider === (index === 2 ? 'codex' : 'claude_code'))
  const configured = roles.every((v,i) => options(i).some(a => a.alias === v)) && claude1 !== claude2
  const previous = jobs.filter(j => ['approved','committed'].includes(j.phase) && j.claude && j.developer === writer &&
    j.topic === specialty && j.directory === directory.trim())
  const active = jobs.some(j => j.active)
  useEffect(() => {
    if (!visible) return
    let disposed = false
    const refresh = () => api.personalReviews().then(items => { if (!disposed) setJobs(items) })
      .catch(e => { if (!disposed) setError((e as {detail?:string}).detail || String(e)) })
    void refresh()
    const timer = window.setInterval(refresh, active ? 3500 : 20000)
    return () => { disposed = true; window.clearInterval(timer) }
  }, [visible, active])
  async function act(fn: () => Promise<void>) {
    setBusy(true)
    setError('')
    try { await fn() } catch (e) { setError((e as {detail?:string}).detail || String(e)) } finally { setBusy(false) }
  }
  async function inspect(id: string) {
    const terminal = await api.getTerminal(id)
    await open(terminal.session_name, id, terminal.provider)
  }
  return <details className="rounded-xl border border-emerald-900 bg-gray-900 p-4" onToggle={e => show(e.currentTarget.open)}>
    <summary className="cursor-pointer font-semibold text-emerald-300">Superviseur · Claude → tests → Codex</summary>
    <fieldset disabled={busy} className="grid gap-3 mt-4">
      <div className="grid gap-3 lg:grid-cols-3">
        {labels.map((label,i) => <label key={label}>{label}
          <select className={control} value={roles[i]} onChange={e => {
            const next = roles.map((v,k) => i === k ? e.target.value : v)
            setRoles(next)
            setResume('')
            try { localStorage.setItem(storageKey,JSON.stringify(next)) } catch { /* Optional */ }
          }}>
            <option value="">Choisir un profil</option>
            {options(i).map(a => <option key={a.alias}>{a.alias}</option>)}
          </select>
        </label>)}
      </div>
      {!configured && <p>Ajoutez et connectez deux profils Claude distincts et un profil Codex dans Mes comptes.</p>}
      <label>Tâche<textarea className={control} rows={3} value={task} maxLength={6000} onChange={e => setTask(e.target.value)}
        placeholder="Ajouter Google Pay au connecteur Stripe" /></label>
      <label>Racine du dépôt Git propre<input className={control} value={directory} onChange={e => setDirectory(e.target.value)} placeholder="/srv/projet"/></label>
      <div className="grid gap-3 sm:grid-cols-2">
        <label>Spécialité<select className={control} value={topic} onChange={e => setTopic(e.target.value)}>
          <option value="">Automatique · {suggestTopic(task) ? topics[suggestTopic(task) as keyof typeof topics] : 'préciser le sujet'}</option>
          {Object.entries(topics).map(([k,v]) => <option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>Tests du projet<select className={control} value={tests} onChange={e => setTests(e.target.value)}>
          <option value="">Choisir la commande</option>
          <option value="npm">npm test</option><option value="vitest">Vitest</option>
          <option value="pytest">python3 -m pytest -q</option><option value="artisan">php artisan test</option>
        </select></label>
      </div>
      {previous.length > 0 && <label>Contexte Claude<select className={control} value={resume} onChange={e => setResume(e.target.value)}>
        <option value="">Nouvelle session</option>
        {previous.map(j => <option key={j.id} value={j.id}>Continuer · {j.claude} · {j.tree.slice(0,8)}</option>)}
      </select></label>}
      <details className="rounded-lg border border-gray-700 p-3" onToggle={e => {
        if (e.currentTarget.open) void act(async () => setCredit(await api.creditInfo()))
      }}>
        <summary className="cursor-pointer">Relais API facultatif · {slots.length ? slots.join(' → ') : 'désactivé'}</summary>
        <p className="my-2">Uniquement si les deux compteurs indiquent 100 % avant un passage. Les clés d’une même organisation partagent le même solde. Vérifiez la facturation avant activation.</p>
        {credit && <>
          {credit.claude.map(a => <div key={a.alias} className="my-2 flex flex-wrap gap-3">
            <span>{a.alias} · {a.exhausted ? 'limite atteinte' : 'disponible ou inconnu'}</span>
            <button type="button" className="text-emerald-300" onClick={() => act(async () => setCredit(await api.setupMeter(a.alias)))}>Installer le compteur Claude puis redémarrer le CLI</button>
          </div>)}
          <p>Sur le serveur, déposez les clés dans <code className="break-all">{credit.directory}</code> (dossier 700, fichiers api-1 à api-3 en 600). Utilisez la commande locale indiquée dans le guide. Ne collez aucune clé ici.</p>
          <button type="button" className="text-emerald-300 my-2" onClick={() => act(async () => setCredit(await api.creditInfo()))}>Actualiser les connecteurs</button>
          {credit.slots.map(slot => <label key={slot} className="block my-1"><input type="checkbox" checked={slots.includes(slot)}
            onChange={e => setSlots(e.target.checked ? [...slots,slot] : slots.filter(s => s !== slot))}/> Activer {slot}</label>)}
          <label>Sonnet · budget estimatif en dollars par passage (1 à 20, dépassement possible)<input className={control} type="number" min={1} max={20} value={budget} onChange={e => setBudget(Number(e.target.value))}/></label>
        </>}
      </details>
      <p>Trois passages maximum. Les tests exécutent du code local. Utilisez un dépôt de confiance. Commit sur demande, aucun push.</p>
      <button type="button" className={button} disabled={!configured || !specialty || !directory.startsWith('/') || !task.trim() || !tests}
        onClick={() => act(async () => {
          const job = await api.startReview({claude1,claude2,codex,directory,topic:specialty,tests,task,
            resume: previous.find(j => j.id === resume)?.id || null, connectors: slots, budget})
          setJobs(old => [job,...old.filter(j => j.id !== job.id)])
          setTask(''); setResume(''); setSlots([])
        })}>Lancer {configured && specialty ? writer + ' → ' + codex : 'le cycle'}</button>
      {error && <span role="alert" className="text-amber-300">{error}</span>}
      {jobs.map(j => <article key={j.id} className="border-t border-gray-700 pt-3 space-y-2 break-words">
        <strong>{phases[j.phase]} · {j.cycle}/3 · {j.connector || j.developer} → {j.reviewer}</strong>
        <p>{j.directory} · {topics[j.topic as keyof typeof topics]} · {j.id.slice(0,8)}</p>
        <p>{j.detail}</p>
        <div className="flex flex-wrap gap-4 text-emerald-300">
          {[j.claude,j.codex].map((id,i) => id && <button key={id} type="button" onClick={() => act(() => inspect(id))}>Voir {i ? 'Codex' : 'Claude'} · {id}</button>)}
          {j.active && <button type="button" className="text-amber-300" onClick={() => act(async () => {
            await api.reviewAction(j.id,'stop')
            setJobs(await api.personalReviews())
          })}>Arrêter après l’étape en cours</button>}
          {j.phase === 'approved' && <button type="button" className={button} onClick={() => act(async () => {
            await api.reviewAction(j.id,'commit')
            setJobs(await api.personalReviews())
          })}>Créer le commit local · {j.tree.slice(0,8)}</button>}
        </div>
      </article>)}
    </fieldset>
  </details>
}
