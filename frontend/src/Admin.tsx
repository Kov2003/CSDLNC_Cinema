import { useState } from 'react'
import { BarChart3, CalendarDays, Film, Users } from 'lucide-react'
import { AdminAccounts, AdminMovies, type AdminMovie } from './AdminCatalogue'
import { AdminShowtimes } from './AdminShowtimes'
import { Dashboard } from './Dashboard'
import { SyncNotice } from './admin-controls'

const tabs = [
  { id: 'reports', label: 'Tổng quan', icon: BarChart3 },
  { id: 'movies', label: 'Phim', icon: Film },
  { id: 'showtimes', label: 'Suất chiếu', icon: CalendarDays },
  { id: 'accounts', label: 'Tài khoản', icon: Users },
] as const

type Tab = (typeof tabs)[number]['id']

export function Admin({ token, accountId, onChanged }: { token: string; accountId: string; onChanged: () => void }) {
  const [tab, setTab] = useState<Tab>('reports')
  const [movieFilter, setMovieFilter] = useState<Pick<AdminMovie, 'id' | 'title'> | null>(null)
  const [syncPending, setSyncPending] = useState<boolean | null>(null)
  const [revision, setRevision] = useState(0)

  function updateCatalogue(pending: boolean) {
    setSyncPending(pending)
    setRevision(value => value + 1)
  }

  function showSchedules(movie: AdminMovie) {
    setMovieFilter({ id: movie.id, title: movie.title })
    setTab('showtimes')
  }

  return (
    <div className="grid min-w-0 gap-6">
      <h1 className="text-3xl font-bold tracking-tight text-white md:text-4xl">Quản trị</h1>
      <nav className="admin-tabs" aria-label="Mục quản trị">
        {tabs.map(({ id, label, icon: Icon }) => (
          <button key={id} type="button" aria-current={tab === id ? 'page' : undefined} data-testid={'admin-tab-' + id}
            onClick={() => { if (id === 'showtimes' && tab !== 'showtimes') setMovieFilter(null); setTab(id) }}>
            <Icon size={17} aria-hidden />{label}
          </button>
        ))}
      </nav>
      {(tab === 'movies' || tab === 'accounts') && (
        <SyncNotice token={token} pending={syncPending} revision={revision} onUpdate={setSyncPending} onSynced={onChanged} />
      )}
      {tab === 'reports' && <Dashboard token={token} />}
      {tab === 'movies' && <AdminMovies token={token} onChanged={pending => {
        updateCatalogue(pending)
        onChanged()
      }} onShowSchedules={showSchedules} />}
      {tab === 'showtimes' && <AdminShowtimes token={token} movieFilter={movieFilter}
        onClearMovie={() => setMovieFilter(null)} onChanged={onChanged} />}
      {tab === 'accounts' && <AdminAccounts token={token} accountId={accountId} onChanged={updateCatalogue} />}
    </div>
  )
}
