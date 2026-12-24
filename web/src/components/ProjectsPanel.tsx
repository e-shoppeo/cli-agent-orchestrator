import { useCallback, useEffect, useState } from 'react'
import { api, type LoginState, type PersonalAccount, type Project, type ProjectBatch, type ProjectSummary } from '../api'

const input = 'w-full min-w-0 rounded-lg bg-gray-950 border border-gray-700 px-3 py-2 text-gray-100'
const button = 'rounded-lg bg-emerald-700 hover:bg-emerald-600 px-3 py-2 text-white disabled:opacity-50'
const link = 'text-emerald-300 disabled:opacity-50'
const card = 'rounded-xl border border-gray-700 bg-gray-800/60 p-4 grid gap-3'
const PHASES: Record<string, string> = {
  planning: 'Découpage', working: 'En cours', queued: 'En attente', coding: 'Développe', reviewing: 'Relecture',
  merging: 'Assemblage', done: 'Terminé', blocked: 'À voir', stopped: 'Arrêté',
}
const chosenKey = 'cao.project'
const label = (a: PersonalAccount) => `${a.provider === 'codex' ? 'Codex' : 'Claude'} ${a.alias}`
const message = (e: unknown) => (e as { status?: number })?.status === 403
  ? 'Accès refusé : ouvrez le lien complet avec le jeton.' : (e as { detail?: string })?.detail || String(e)

function Login({ account, done }: { account: PersonalAccount; done: () => void }) {
  const [state, setState] = useState<LoginState>()
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const waiting = Boolean(state?.active)
  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => {
      api.loginState(account).then(next => { setState(next); if (next.ok) done() }).catch(e => setError(message(e)))
    }, 3000)
    return () => window.clearInterval(timer)
  }, [waiting, account, done])
  const act = (call: Promise<LoginState>) => {
    setError('')
    call.then(next => { setState(next); if (next.ok) done() }).catch(e => setError(message(e)))
  }
  return <div className="grid gap-2">
    {!waiting && <button type="button" className={link + ' text-left'} onClick={() => act(api.startLogin(account))}>
      {account.identity ? 'Changer de compte' : 'Connecter'}</button>}
    {waiting && state?.url && <a className={link + ' break-all underline'} href={state.url} target="_blank" rel="noreferrer">
      1. Ouvrir la page de connexion</a>}
    {waiting && state?.code && <p>2. Code à saisir : <strong className="select-all">{state.code}</strong></p>}
    {waiting && state?.needs_code && <form className="flex gap-2" onSubmit={e => {
      e.preventDefault()
      act(api.sendLoginCode(account, code.trim()))
      setCode('')
    }}>
      <input className={input} aria-label="Code de connexion" placeholder="2. Coller le code reçu" value={code}
        autoComplete="off" onChange={e => setCode(e.target.value)} />
      <button className={button} disabled={!code.trim()}>Valider</button>
    </form>}
    {state && !state.active && !state.ok && <p className="text-amber-300">Connexion non terminée. Recommencez.</p>}
    {error && <p role="alert" className="text-amber-300">{error}</p>}
  </div>
}

function Accounts({ accounts, refresh, act }: {
  accounts: PersonalAccount[]; refresh: () => void; act: (fn: () => Promise<unknown>) => void
}) {
  const [provider, setProvider] = useState('claude_code')
  const [alias, setAlias] = useState('')
  const ready = accounts.filter(a => a.identity && !a.duplicate_of)
  return <details className={card} open={ready.length === 0 || undefined}>
    <summary className="cursor-pointer font-semibold">Comptes · {ready.length ? ready.map(label).join(', ') : 'aucun connecté'}</summary>
    <div className="grid gap-3 mt-3">
      {accounts.map(a => <div key={label(a)} className="border-t border-gray-700 pt-2">
        <strong>{label(a)}</strong> · {a.identity || 'non connecté'}
        {a.duplicate_of && <span className="text-amber-300"> · même abonnement que {a.duplicate_of}, ignoré</span>}
        <Login account={a} done={refresh} />
        <button type="button" className="text-gray-400" onClick={() => act(() => api.forgetPersonal(a))}>Retirer</button>
      </div>)}
      <form className="flex flex-wrap gap-2" onSubmit={e => {
        e.preventDefault()
        act(async () => { await api.registerPersonal(provider, alias); setAlias('') })
      }}>
        <select aria-label="Type de compte" className={input + ' sm:!w-auto'} value={provider} onChange={e => setProvider(e.target.value)}>
          <option value="claude_code">Claude</option><option value="codex">Codex</option>
        </select>
        <input aria-label="Nom du compte" className={input + ' sm:!w-auto'} placeholder="Nom, ex. claude1" maxLength={24} value={alias}
          onChange={e => setAlias(e.target.value.toLowerCase())} />
        <button className={button} disabled={!/^[a-z][a-z0-9-]{0,23}$/.test(alias)}>Ajouter un compte</button>
      </form>
    </div>
  </details>
}

function Batch({ batch, act }: { batch: ProjectBatch; act: (action: 'stop' | 'retry') => void }) {
  const done = batch.tasks.filter(t => t.phase === 'done').length
  const tokens = batch.tokens + batch.tasks.reduce((sum, t) => sum + t.tokens, 0)
  return <article className={card}>
    <p className="whitespace-pre-wrap break-words rounded-lg bg-emerald-950 p-3">{batch.text}</p>
    {batch.reply && <p className="whitespace-pre-wrap break-words">{batch.reply}</p>}
    <p className="text-gray-400">
      {PHASES[batch.phase]}{batch.phase === 'planning' && batch.account && ` · ${batch.account}`}
      {batch.tasks.length > 0 && ` · ${done}/${batch.tasks.length} tâches`}
      {tokens > 0 && ` · ${Math.ceil(tokens / 1000)} k tokens`}
      {batch.active && <> · <button type="button" className="text-amber-300" onClick={() => act('stop')}>Arrêter</button></>}
      {!batch.active && (batch.phase === 'stopped' || done < batch.tasks.length) &&
        <> · <button type="button" className={link} onClick={() => act('retry')}>Relancer ce qui manque</button></>}
    </p>
    {batch.detail && <p role="status" className="text-amber-300">{batch.detail}</p>}
    <ul className="grid gap-1">
      {batch.tasks.map(t => <li key={t.number} className="border-t border-gray-700 pt-1 break-words">
        <details>
          <summary className="cursor-pointer">
            <span className={t.phase === 'done' ? 'text-emerald-300' : t.phase === 'blocked' ? 'text-amber-300' : 'text-sky-300'}>{PHASES[t.phase]}</span>
            {' '}· {t.title}{t.account && ` · ${t.phase === 'reviewing' ? t.reviewer : t.account}`}
          </summary>
          <p className="text-gray-400">{t.repo} · {t.passes} passage{t.passes > 1 ? 's' : ''}{t.reviewer && ` · relu par ${t.reviewer}`}</p>
          <p className="whitespace-pre-wrap">{t.instructions}</p>
        </details>
        {t.detail && t.phase === 'blocked' && <p className="text-amber-300">{t.detail}</p>}
        {t.detail && t.phase === 'done' && <p className="text-gray-400">{t.detail}</p>}
      </li>)}
    </ul>
  </article>
}

export function ProjectsPanel() {
  const [accounts, setAccounts] = useState<PersonalAccount[]>([])
  const [list, setList] = useState<ProjectSummary[]>([])
  const [folders, setFolders] = useState<string[]>([])
  const [chosen, setChosen] = useState(() => { try { return localStorage.getItem(chosenKey) || '' } catch { return '' } })
  const [project, setProject] = useState<Project>()
  const [text, setText] = useState('')
  const [name, setName] = useState('')
  const [directory, setDirectory] = useState('')
  const [memory, setMemory] = useState<string>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(() => {
    Promise.all([api.projects(), api.personalAccounts()])
      .then(([p, a]) => { setList(p.projects); setFolders(p.folders); setAccounts(a) })
      .catch(e => setError(message(e)))
  }, [])
  useEffect(refresh, [refresh])

  const id = list.some(p => p.id === chosen) ? chosen : ''
  const active = Boolean(project?.batches.some(b => b.active))
  useEffect(() => {
    if (!id) { setProject(undefined); return }
    let gone = false
    const read = () => api.project(id).then(p => { if (!gone) setProject(p) }).catch(e => { if (!gone) setError(message(e)) })
    void read()
    const timer = window.setInterval(read, active ? 3000 : 20000)
    return () => { gone = true; window.clearInterval(timer) }
  }, [id, active])

  function choose(next: string) {
    setChosen(next)
    setMemory(undefined)
    try { localStorage.setItem(chosenKey, next) } catch { /* Optional preference */ }
  }
  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try { await fn(); refresh() } catch (e) { setError(message(e)) } finally { setBusy(false) }
  }
  const shown = project?.id === id ? project : undefined
  const finished = shown?.batches.some(b => b.tasks.some(t => t.phase === 'done'))

  return <div className="grid gap-4 text-sm text-gray-200 max-w-4xl mx-auto">
    <Accounts accounts={accounts} refresh={refresh} act={fn => void act(fn)} />
    {error && <p role="alert" className="text-amber-300">{error}</p>}
    <select aria-label="Projet" className={input} value={id} onChange={e => choose(e.target.value)}>
      <option value="">Nouveau projet</option>
      {list.map(p => <option key={p.id} value={p.id}>{p.name} · {p.repos.length} dépôt{p.repos.length > 1 ? 's' : ''}</option>)}
    </select>
    {!id && <form className={card} onSubmit={e => {
      e.preventDefault()
      void act(async () => {
        const created = await api.createProject(name, directory)
        setName(''); setDirectory('')
        choose(created.id)
      })
    }}>
      <input aria-label="Nom du projet" className={input} placeholder="Nom, ex. CMS" maxLength={80} value={name} onChange={e => setName(e.target.value)} />
      <input aria-label="Dossier" className={input} placeholder="Dossier d’un dépôt, ou dossier qui en contient plusieurs"
        list="project-folders" value={directory} onChange={e => setDirectory(e.target.value)} />
      <datalist id="project-folders">{folders.map(f => <option key={f} value={f} />)}</datalist>
      <button className={button} disabled={busy || !name.trim() || !directory.startsWith('/')}>Créer le projet</button>
    </form>}
    {shown && <>
      {shown.batches.map(b => <Batch key={b.id} batch={b}
        act={action => void act(async () => setProject(await api.projectMessageAction(id, b.id, action)))} />)}
      <form className={card} onSubmit={e => {
        e.preventDefault()
        void act(async () => { setProject(await api.sendToProject(id, text)); setText('') })
      }}>
        <textarea aria-label="Message" className={input} rows={5} maxLength={20000} value={text} onChange={e => setText(e.target.value)}
          placeholder="Tout ce qu’il y a à faire. Le travail est découpé et réparti entre vos comptes." />
        <button className={button} disabled={busy || !text.trim()}>Envoyer</button>
      </form>
      {finished && !active && <button type="button" className={button} disabled={busy}
        onClick={() => void act(async () => setProject(await api.pushProject(id)))}>Envoyer la branche sur GitHub (sans fusionner)</button>}
      {Object.entries(shown.pushed).filter(([, url]) => url).map(([repo, url]) =>
        <a key={repo} className={link + ' underline'} href={url} target="_blank" rel="noreferrer">{repo} : voir et fusionner sur GitHub</a>)}
      <details className={card}>
        <summary className="cursor-pointer">Mémoire commune et réglages</summary>
        <p className="mt-3 break-words text-gray-400">{Object.keys(shown.repos).join(', ')} · branche {shown.branch}</p>
        <textarea aria-label="Mémoire du projet" className={input} rows={8} maxLength={20000} value={memory ?? shown.memory}
          onChange={e => setMemory(e.target.value)} />
        <div className="flex flex-wrap gap-4">
          <button type="button" className={link} disabled={busy || memory === undefined} onClick={() => void act(async () => {
            setProject(await api.saveProjectMemory(id, memory ?? ''))
            setMemory(undefined)
          })}>Enregistrer la mémoire</button>
          <button type="button" className="text-amber-300" disabled={busy || active} onClick={() => {
            if (window.confirm('Supprimer cette conversation et ses copies de travail ? Les branches Git restent.'))
              void act(async () => { await api.deleteProject(id); choose('') })
          }}>Supprimer le projet</button>
        </div>
      </details>
    </>}
  </div>
}
