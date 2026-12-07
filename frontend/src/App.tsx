import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Clapperboard, LogIn, LogOut, X } from 'lucide-react'
import { ApiError, errorMessage, request } from './api'
import type { Session } from './api'
import { Tickets } from './Tickets'
import { Admin } from './Admin'
import { History } from './History'

type ActiveSession = Session & { validUntil: number }
type Page = 'tickets' | 'history' | 'admin'
const sessionKey = 'cinemabooking.session'

function readSession(): ActiveSession | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(sessionKey) ?? 'null') as ActiveSession | null
    return value?.access_token && value.user?.id && value.validUntil > Date.now() ? value : null
  } catch {
    return null
  }
}

export function App() {
  const [session, setSession] = useState(readSession)
  const [page, setPage] = useState<Page>('tickets')
  const [loginOpen, setLoginOpen] = useState(false)
  const [nextPage, setNextPage] = useState<Page>('tickets')
  const dialog = useRef<HTMLDialogElement>(null)
  const [loginError, setLoginError] = useState('')
  const [pendingLogin, setPendingLogin] = useState(false)
  const [catalogueRevision, setCatalogueRevision] = useState(0)

  useEffect(() => {
    if (!session) return
    const timer = window.setTimeout(signOut, Math.max(0, session.validUntil - Date.now()))
    return () => window.clearTimeout(timer)
  }, [session])

  useEffect(() => {
    if (loginOpen && !dialog.current?.open) dialog.current?.showModal()
    if (!loginOpen && dialog.current?.open) dialog.current.close()
  }, [loginOpen])

  function signOut() {
    sessionStorage.removeItem(sessionKey)
    setSession(null)
    setPage('tickets')
  }

  function openLogin(destination: Page = 'tickets') {
    setNextPage(destination)
    setLoginError('')
    setLoginOpen(true)
  }

  function navigate(destination: Page) {
    if (destination !== 'tickets' && !session) openLogin(destination)
    else setPage(destination)
  }

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    setPendingLogin(true)
    setLoginError('')
    try {
      const result = await request<Session>('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: data.get('email'), password: data.get('password') }),
      })
      const current = { ...result, validUntil: Date.now() + result.expires_in * 1000 }
      sessionStorage.setItem(sessionKey, JSON.stringify(current))
      setSession(current)
      form.reset()
      setPage(nextPage)
      setLoginOpen(false)
    } catch (error) {
      setLoginError(errorMessage(error))
    } finally {
      setPendingLogin(false)
    }
  }

  return (
    <>
      <header className="topbar">
        <div className="wrap topbar-inner">
          <button className="brand" onClick={() => navigate('tickets')}>
            <span className="brand-icon"><Clapperboard size={21} aria-hidden /></span>
            <span>Cinema<span className="brand-accent">Booking</span></span>
          </button>
          <nav aria-label="Điều hướng chính">
            <button aria-current={page === 'tickets' ? 'page' : undefined} onClick={() => navigate('tickets')}>Đặt vé</button>
            <button data-testid="nav-history" aria-current={page === 'history' ? 'page' : undefined} onClick={() => navigate('history')}>Vé của tôi</button>
            {session?.user.role === 'ADMIN' && (
              <button data-testid="nav-admin" aria-current={page === 'admin' ? 'page' : undefined} onClick={() => navigate('admin')}>Quản trị</button>
            )}
          </nav>
          {session ? (
            <div className="account"><span>{session.user.display_name}</span>
              <button className="icon-button" aria-label="Đăng xuất" title="Đăng xuất" onClick={signOut}><LogOut size={18} aria-hidden /></button>
            </div>
          ) : <button className="button login-button" onClick={() => openLogin()}><LogIn size={17} aria-hidden /> Đăng nhập</button>}
        </div>
      </header>

      <main className="wrap page-main">
        <div hidden={page !== 'tickets'}>
          <Tickets session={session} catalogueRevision={catalogueRevision} onLogin={openLogin} onHistory={() => navigate('history')}
            onUnauthorized={(error) => { if (error instanceof ApiError && error.status === 401) signOut() }} />
        </div>
        {page === 'history' && session && <History token={session.access_token} />}
        {page === 'admin' && session?.user.role === 'ADMIN' && (
          <Admin token={session.access_token} accountId={session.user.id}
            onChanged={() => setCatalogueRevision(revision => revision + 1)} />
        )}
      </main>

      <dialog ref={dialog} className="login-dialog" aria-labelledby="login-title" onClose={() => setLoginOpen(false)}>
        <form className="grid gap-4" onSubmit={login}>
          <div className="flex items-center justify-between gap-4">
            <h2 id="login-title">Đăng nhập</h2>
            <button className="icon-button" type="button" aria-label="Đóng" onClick={() => setLoginOpen(false)}><X size={20} aria-hidden /></button>
          </div>
          <label>Email<input className="field mt-1" type="email" name="email" autoComplete="username" required /></label>
          <label>Mật khẩu<input className="field mt-1" type="password" name="password" autoComplete="current-password" required /></label>
          {loginError && <p className="notice notice-error" role="alert">{loginError}</p>}
          <button className="button button-primary" type="submit" data-testid="login-submit" disabled={pendingLogin}>
            {pendingLogin ? 'Đang đăng nhập…' : 'Đăng nhập'}
          </button>
        </form>
      </dialog>
    </>
  )
}
