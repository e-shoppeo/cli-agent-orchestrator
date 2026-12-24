import { useCallback, useState } from 'react'
import { Accounts } from './PersonalLogin'
import { Chefs } from './Chefs'
import { api, type PersonalAccount, type Session } from '../api'

import { topics, suggestTopic } from './reviewTopics'
import { ReviewPanel } from './ReviewPanel'
export { suggestTopic } from './reviewTopics'
type Topic = keyof typeof topics
const key = (a: PersonalAccount) => a.provider + '.' + a.alias
const input = 'rounded-lg bg-gray-950 border border-gray-700 px-3 py-2 min-w-0 text-gray-100'
const button = 'rounded-lg bg-emerald-700 hover:bg-emerald-600 px-3 py-2 text-white disabled:opacity-50'

export function PersonalAgents({ sessions, open }: {
  sessions: Session[]
  open: (session: string, id: string, provider: string) => Promise<void>
}) {
  // Rendered on first opening, then kept so typed text survives closing the panel.
  const [opened, setOpened] = useState(false)
  const [accounts, setAccounts] = useState<PersonalAccount[]>([])
  const [chosen, choose] = useState('')
  const [dir, setDir] = useState('')
  const [topic, setTopic] = useState('')
  const [task, setTask] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const account = accounts.find(a => key(a) === chosen)
  const specialty = topic || suggestTopic(task)
  const prefix = account && specialty ? `cao-${specialty}-${account.provider === 'codex' ? 'cx' : 'cc'}-${account.alias}-` : ''
  const previous = sessions.filter(s => prefix && s.id.startsWith(prefix) && /^[a-f0-9]{8}$/.test(s.id.slice(prefix.length)))
  const refresh = useCallback(async () => setAccounts(await api.personalAccounts()), [])
  async function run(fn: () => Promise<void>) {
    setBusy(true)
    setError('')
    try { await fn() } catch (e) {
      setError((e as {status?: number})?.status === 403 ? 'Activez le mode personnel avec un jeton CAO privé sur le serveur.' : String(e))
    } finally { setBusy(false) }
  }
  return <details className="rounded-xl border border-gray-700 bg-gray-800/60 p-5 text-gray-200 text-sm"
    onToggle={e => { if (!e.currentTarget.open) return
      setOpened(true)
      void run(refresh)
    }}>
    <summary className="cursor-pointer font-semibold">Mes chefs et mes comptes</summary>
    {opened && <fieldset disabled={busy} className="mt-4 grid gap-3">
      <Chefs open={open} />
      <Accounts accounts={accounts} refresh={refresh} act={fn => void run(async () => { await fn(); await refresh() })} />
      <details><summary className="cursor-pointer text-gray-400">Ancien mode, sans chef (facultatif)</summary><div className="mt-3 grid gap-3">
      <ReviewPanel accounts={accounts} open={open} />
      <select className={input} aria-label="Compte personnel" value={chosen} onChange={e => choose(e.target.value)}>
        <option value="">Choisir un profil personnel</option>
        {accounts.map(a => <option key={key(a)} value={key(a)}>{a.provider === 'codex' ? 'Codex' : 'Claude Code'} · {a.alias} · {a.identity || 'non connecté'}</option>)}
      </select>
      {account && <>
        <textarea className={input} placeholder="Nouvelle tâche facultative, ex. Ajouter Google Pay à Stripe" maxLength={8000} value={task} onChange={e => setTask(e.target.value)} />
        <select className={input} aria-label="Spécialité" value={topic} onChange={e => setTopic(e.target.value)}>
          <option value="">Détection automatique · {suggestTopic(task) ? topics[suggestTopic(task) as Topic] : 'préciser la spécialité'}</option>
          {Object.entries(topics).map(([k, v]) => <option value={k} key={k}>{v}</option>)}
        </select>
        {previous.map(s => <button type="button" key={s.id} className="text-left text-emerald-300" onClick={() => run(async () => {
          const { terminals } = await api.getSession(s.id)
          const main = terminals.find(t => t.provider === account.provider && t.agent_profile === 'personal-specialist')
          if (!main || terminals.length !== 1) throw Error('Sélectionnez le terminal dans la liste des sessions.')
          await open(s.id, main.id, main.provider)
        })}>Rouvrir {s.id} · sans envoyer le texte ci-dessus</button>)}
        <input className={input} aria-label="Dossier du projet" placeholder="/chemin/du/projet" value={dir} onChange={e => setDir(e.target.value)} />
        {specialty && <p>Nouvelle session · fiche commune proposée dans <code>.cao-team/{specialty}.md</code>. Relisez-la avant partage.</p>}
        <button type="button" className={button} disabled={!specialty || !dir.startsWith('/')} onClick={() => run(async () => {
          const t = await api.launchPersonal(account, dir, specialty, task)
          setTask('')
          await open(t.session_name, t.id, t.provider)
        })}>Nouvelle session{task.trim() ? ' et envoi de la tâche' : ''}</button>
      </>}
      </div></details>
      {busy && <span role="status">En cours…</span>}
      {error && <span className="text-amber-300" role="alert">{error}</span>}
    </fieldset>}
  </details>
}
