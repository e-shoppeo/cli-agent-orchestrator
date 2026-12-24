import { useEffect, useState } from 'react'
import { api, type LoginState, type PersonalAccount } from '../api'

const input = 'w-full min-w-0 rounded-lg bg-gray-950 border border-gray-700 px-3 py-2 text-gray-100'
const button = 'rounded-lg bg-emerald-700 hover:bg-emerald-600 px-3 py-2 text-white disabled:opacity-50'
const link = 'text-emerald-300 disabled:opacity-50'
const card = 'rounded-xl border border-gray-700 bg-gray-800/60 p-4 grid gap-3'
const label = (a: PersonalAccount) => `${a.provider === 'codex' ? 'Codex' : 'Claude'} ${a.alias}`
export const message = (e: unknown) => (e as { status?: number })?.status === 403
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

export function Accounts({ accounts, refresh, act }: {
  accounts: PersonalAccount[]; refresh: () => Promise<void>; act: (fn: () => Promise<unknown>) => void
}) {
  const [provider, setProvider] = useState('claude_code')
  const [alias, setAlias] = useState('')
  const ready = accounts.filter(a => a.identity && !a.duplicate_of)
  return <details className={card}>
    <summary className="cursor-pointer font-semibold">Mes comptes · {ready.length ? ready.map(label).join(', ') : 'aucun connecté'}</summary>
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
