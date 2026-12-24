import { useCallback, useEffect, useState } from 'react'
import { api, type Chef } from '../api'
import { message } from './PersonalLogin'

const input = 'w-full min-w-0 rounded-lg bg-gray-950 border border-gray-700 px-3 py-2 text-gray-100'
const button = 'rounded-lg bg-emerald-700 hover:bg-emerald-600 px-3 py-2 text-white disabled:opacity-50'
const EVERY: Record<string, string> = {
  '*/30 * * * *': 'toutes les 30 min', '0 * * * *': 'toutes les heures', '0 */2 * * *': 'toutes les 2 h',
  '0 */3 * * *': 'toutes les 3 h', '0 */6 * * *': 'toutes les 6 h', '': 'jamais',
}

function Reminder({ chef, act }: { chef: Chef; act: (fn: () => Promise<unknown>) => void }) {
  const saved = chef.reminder?.enabled ? chef.reminder.schedule : ''
  const [schedule, setSchedule] = useState(saved)
  const [text, setText] = useState(chef.reminder?.prompt_template ?? '')
  return <details>
    <summary className="cursor-pointer text-gray-400">Message automatique : {EVERY[saved] ?? saved}</summary>
    <div className="mt-2 grid gap-2">
      <select aria-label={`Fréquence ${chef.name}`} className={input} value={schedule} onChange={e => setSchedule(e.target.value)}>
        {!(schedule in EVERY) && <option value={schedule}>{schedule}</option>}
        {Object.entries(EVERY).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <textarea aria-label={`Message ${chef.name}`} className={input} rows={4} maxLength={8000} value={text} onChange={e => setText(e.target.value)} />
      <button type="button" className={button} disabled={!text.trim()}
        onClick={() => act(() => api.setChefReminder(chef.name, schedule, text))}>Enregistrer</button>
    </div>
  </details>
}

export function Chefs({ open }: { open: (session: string, id: string, provider: string) => Promise<void> }) {
  const [chefs, setChefs] = useState<Chef[]>([])
  const [name, setName] = useState('')
  const [directory, setDirectory] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const refresh = useCallback(async () => setChefs(await api.chefs()), [])
  useEffect(() => { refresh().catch(e => setError(message(e))) }, [refresh])
  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try { await fn(); await refresh() } catch (e) { setError(message(e)) } finally { setBusy(false) }
  }
  const talk = (chef: string, folder: string) => act(async () => {
    const t = await api.openChef(chef, folder)
    await open(t.session_name, t.id, t.provider)
  })
  return <fieldset disabled={busy} className="grid gap-3">
    {chefs.map(c => <div key={c.name} className="rounded-xl border border-gray-700 bg-gray-800/60 p-4 grid gap-2">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className={button} onClick={() => void talk(c.name, c.directory)}>
          {c.terminal ? 'Parler au chef' : 'Démarrer le chef'} {c.name}</button>
        <span className="text-gray-400 break-all">{c.directory}</span>
      </div>
      <Reminder key={JSON.stringify(c.reminder)} chef={c} act={fn => void act(fn)} />
    </div>)}
    <form className="flex flex-wrap gap-2" onSubmit={e => {
      e.preventDefault()
      void talk(name, directory).then(() => { setName(''); setDirectory('') })
    }}>
      <input aria-label="Nom du chef" className={input + ' sm:!w-auto'} placeholder="Nouveau chef, ex. cms" maxLength={24} value={name}
        onChange={e => setName(e.target.value.toLowerCase())} />
      <input aria-label="Dossier du chef" className={input + ' sm:!w-auto sm:flex-1'} placeholder="Dossier, ex. /home/nicolas/GitHub/CMS" value={directory}
        onChange={e => setDirectory(e.target.value)} />
      <button className={button} disabled={!/^[a-z][a-z0-9-]{0,23}$/.test(name) || !directory.startsWith('/')}>Créer le chef</button>
    </form>
    {busy && <span role="status">En cours…</span>}
    {error && <p role="alert" className="text-amber-300">{error}</p>}
  </fieldset>
}
