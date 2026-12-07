import { useState } from 'react'
import { Film, Plus, UserRound } from 'lucide-react'
import { request, type Account, type Movie } from './api'
import { AdminList, AdminModal, matchesSearch, SearchField, useAdminList, useAdminMutation } from './admin-controls'
import type { CatalogueChange } from './admin-controls'

export type AdminMovie = Movie & { is_active: boolean }
type AdminAccount = Account & { is_active: boolean }
type CatalogueProps = { token: string; onChanged: (syncPending: boolean) => void }
type ActiveFilter = 'all' | 'active' | 'inactive'
type RecordEditor<T> = { mode: 'create' } | { mode: 'edit' | 'status'; item: T }

function StatusFilter({ value, onChange, active, inactive }: {
  value: ActiveFilter
  onChange: (value: ActiveFilter) => void
  active: string
  inactive: string
}) {
  return (
    <label className="grid gap-1 text-sm text-muted">
      Trạng thái
      <select className="field" value={value} onChange={event => onChange(event.target.value as ActiveFilter)}>
        <option value="all">Tất cả trạng thái</option>
        <option value="active">{active}</option>
        <option value="inactive">{inactive}</option>
      </select>
    </label>
  )
}

function statusMatches(filter: ActiveFilter, isActive: boolean) {
  return filter === 'all' || (filter === 'active') === isActive
}

export function AdminMovies({ token, onChanged, onShowSchedules }: CatalogueProps & {
  onShowSchedules: (movie: AdminMovie) => void
}) {
  const list = useAdminList<AdminMovie>(token, '/admin/movies')
  const mutation = useAdminMutation()
  const [editor, setEditor] = useState<RecordEditor<AdminMovie> | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<ActiveFilter>('all')
  const item = editor && editor.mode !== 'create' ? editor.item : undefined

  function open(value: RecordEditor<AdminMovie>) {
    mutation.clear()
    setEditor(value)
  }

  function save(data: FormData) {
    if (!editor) return
    const create = editor.mode === 'create'
    const status = editor.mode === 'status'
    const path = item ? '/admin/movies/' + item.id + (status ? '/status' : '') : '/admin/movies'
    const payload = status ? { is_active: !item?.is_active } : {
      title: String(data.get('title') ?? '').trim(),
      synopsis: String(data.get('synopsis') ?? '').trim(),
      duration_minutes: Number(data.get('duration_minutes')),
    }
    const message = status
      ? item?.is_active ? 'Đã ẩn phim.' : 'Đã hiện lại phim.'
      : create ? 'Đã thêm phim.' : 'Đã cập nhật phim.'
    void mutation.run(async () => {
      const result = await request<CatalogueChange<AdminMovie>>(path, {
        token, method: create ? 'POST' : 'PATCH', body: JSON.stringify(payload),
      })
      setEditor(null)
      list.refresh()
      onChanged(result.sync_pending)
    }, message)
  }

  return (
    <section className="panel admin-section" aria-labelledby="admin-movies-heading">
      <div className="admin-section-heading">
        <h2 id="admin-movies-heading"><Film size={20} aria-hidden /> Danh mục phim</h2>
        <button type="button" className="button button-primary" data-testid="admin-add-movie"
          onClick={() => open({ mode: 'create' })}><Plus size={17} aria-hidden /> Thêm phim</button>
      </div>
      <div className="admin-filters">
        <SearchField label="Tìm theo tên phim" value={query} onChange={setQuery} />
        <StatusFilter value={filter} onChange={setFilter} active="Đang hiển thị" inactive="Đã ẩn" />
      </div>
      {mutation.notice && <p className="notice" role="status">{mutation.notice}</p>}
      <AdminList list={list}>{movies => {
        const visible = movies.filter(movie => matchesSearch(query, movie.title) && statusMatches(filter, movie.is_active))
        if (!visible.length) return <p className="p-4 text-muted">Không có phim phù hợp.</p>
        return <ul className="admin-list">{visible.map(movie => (
          <li className="admin-row" key={movie.id} data-testid={'admin-movie-' + movie.id}>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <strong className="break-words">{movie.title}</strong>
                <span className={'admin-status' + (movie.is_active ? ' is-active' : '')}>
                  {movie.is_active ? 'Đang hiển thị' : 'Đã ẩn'}
                </span>
              </div>
              <p className="mt-1 text-sm text-muted">{movie.duration_minutes} phút</p>
            </div>
            <div className="admin-actions">
              <button type="button" className="button" onClick={() => open({ mode: 'edit', item: movie })}>Sửa</button>
              <button type="button" className="button" onClick={() => open({ mode: 'status', item: movie })}>
                {movie.is_active ? 'Ẩn phim' : 'Hiện lại'}
              </button>
            </div>
          </li>
        ))}</ul>
      }}</AdminList>
      {editor && (editor.mode === 'status' ? (
        <AdminModal title={item?.is_active ? 'Ẩn phim' : 'Hiện lại phim'} busy={mutation.busy} error={mutation.error}
          onClose={() => setEditor(null)} onSubmit={save} submitId="admin-confirm-submit"
          submitLabel={item?.is_active ? 'Ẩn phim' : 'Hiện lại'} danger={item?.is_active}
          afterError={item && mutation.errorCode === 'MOVIE_HAS_UPCOMING_SHOWTIMES' && (
            <button type="button" className="button justify-self-start" onClick={() => onShowSchedules(item)}>
              Xem các suất sắp chiếu
            </button>
          )}>
          <p className="break-words text-sm text-muted">{item?.is_active
            ? 'Ẩn phim ' + item.title + ' khỏi danh mục đặt vé của hai chi nhánh?'
            : 'Hiện lại phim ' + item?.title + ' trong danh mục đặt vé?'}</p>
        </AdminModal>
      ) : (
        <AdminModal title={item ? 'Sửa phim' : 'Thêm phim'} busy={mutation.busy}
          error={mutation.error} onClose={() => setEditor(null)} onSubmit={save}>
          <label className="admin-field">Tên phim
            <input name="title" className="field" required maxLength={200} defaultValue={item?.title} autoFocus />
          </label>
          <label className="admin-field">Mô tả
            <textarea name="synopsis" className="field resize-y" rows={4} maxLength={4000} defaultValue={item?.synopsis} />
          </label>
          <label className="admin-field">Thời lượng (phút)
            <input name="duration_minutes" className="field" type="number" min={1} max={32767} step={1}
              required defaultValue={item?.duration_minutes} />
          </label>
        </AdminModal>
      ))}
    </section>
  )
}

type AccountEditor = RecordEditor<AdminAccount> | { mode: 'password'; item: AdminAccount }
type RoleFilter = 'all' | Account['role']

export function AdminAccounts({ token, onChanged, accountId }: CatalogueProps & { accountId: string }) {
  const list = useAdminList<AdminAccount>(token, '/admin/accounts')
  const mutation = useAdminMutation()
  const [editor, setEditor] = useState<AccountEditor | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<ActiveFilter>('all')
  const [role, setRole] = useState<RoleFilter>('all')
  const item = editor && editor.mode !== 'create' ? editor.item : undefined

  function open(value: AccountEditor) {
    mutation.clear()
    setEditor(value)
  }

  function save(data: FormData) {
    if (!editor) return
    const create = editor.mode === 'create'
    const password = String(data.get('password') ?? '')
    const path = item ? '/admin/accounts/' + item.id : '/admin/accounts'
    const method = create ? 'POST' : 'PATCH'
    if (editor.mode === 'password') {
      void mutation.run(async () => {
        await request<{ ok: boolean }>(path + '/password', { token, method, body: JSON.stringify({ password }) })
        setEditor(null)
      }, 'Đã đặt lại mật khẩu.')
      return
    }
    const status = editor.mode === 'status'
    const payload = status ? { is_active: !item?.is_active } : {
      email: String(data.get('email') ?? '').trim(),
      display_name: String(data.get('display_name') ?? '').trim(),
      ...(create ? { password } : {}),
    }
    const message = status
      ? item?.is_active ? 'Đã khóa tài khoản.' : 'Đã mở khóa tài khoản.'
      : create ? 'Đã thêm tài khoản.' : 'Đã cập nhật tài khoản.'
    void mutation.run(async () => {
      const result = await request<CatalogueChange<AdminAccount>>(path + (status ? '/status' : ''), {
        token, method, body: JSON.stringify(payload),
      })
      setEditor(null)
      list.refresh()
      onChanged(result.sync_pending)
    }, message)
  }

  return (
    <section className="panel admin-section" aria-labelledby="admin-accounts-heading">
      <div className="admin-section-heading">
        <h2 id="admin-accounts-heading"><UserRound size={20} aria-hidden /> Tài khoản người dùng</h2>
        <button type="button" className="button button-primary" data-testid="admin-add-account"
          onClick={() => open({ mode: 'create' })}><Plus size={17} aria-hidden /> Thêm tài khoản</button>
      </div>
      <div className="admin-filters">
        <SearchField label="Tìm theo tên hoặc email" value={query} onChange={setQuery} />
        <StatusFilter value={filter} onChange={setFilter} active="Hoạt động" inactive="Đã khóa" />
        <label className="grid gap-1 text-sm text-muted">Vai trò
          <select className="field" value={role} onChange={event => setRole(event.target.value as RoleFilter)}>
            <option value="all">Tất cả vai trò</option>
            <option value="CUSTOMER">Khách hàng</option>
            <option value="ADMIN">Quản trị viên</option>
          </select>
        </label>
      </div>
      {mutation.notice && <p className="notice" role="status">{mutation.notice}</p>}
      <AdminList list={list}>{accounts => {
        const visible = accounts.filter(account => matchesSearch(query, account.display_name, account.email)
          && statusMatches(filter, account.is_active) && (role === 'all' || account.role === role))
        if (!visible.length) return <p className="p-4 text-muted">Không có tài khoản phù hợp.</p>
        return <ul className="admin-list">{visible.map(account => (
          <li className="admin-row" key={account.id} data-testid={'admin-account-' + account.id}>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <strong className="break-words">{account.display_name}</strong>
                <span className={'admin-status' + (account.is_active ? ' is-active' : '')}>
                  {account.is_active ? 'Hoạt động' : 'Đã khóa'}
                </span>
              </div>
              <p className="mt-1 break-words text-sm text-muted">{account.email} · {account.role === 'ADMIN' ? 'Quản trị viên' : 'Khách hàng'}</p>
            </div>
            <div className="admin-actions">
              <button type="button" className="button" onClick={() => open({ mode: 'edit', item: account })}>Sửa</button>
              <button type="button" className="button" onClick={() => open({ mode: 'password', item: account })}>Đặt lại mật khẩu</button>
              <button type="button" className="button" onClick={() => open({ mode: 'status', item: account })}
                disabled={account.id === accountId}
                title={account.id === accountId ? 'Bạn đang dùng tài khoản này' : undefined}>
                {account.is_active ? 'Khóa' : 'Mở khóa'}
              </button>
            </div>
          </li>
        ))}</ul>
      }}</AdminList>
      {editor && (editor.mode === 'status' ? (
        <AdminModal title={item?.is_active ? 'Khóa tài khoản' : 'Mở khóa tài khoản'}
          busy={mutation.busy} error={mutation.error} onClose={() => setEditor(null)} onSubmit={save}
          submitId="admin-confirm-submit" submitLabel={item?.is_active ? 'Khóa tài khoản' : 'Mở khóa'}
          danger={item?.is_active}>
          <p className="break-words text-sm text-muted">{item?.is_active
            ? 'Khóa quyền đăng nhập của ' + item.email + '? Lịch sử đặt vé vẫn được lưu.'
            : 'Mở lại quyền đăng nhập của ' + item?.email + '?'}</p>
        </AdminModal>
      ) : (
        <AdminModal title={editor.mode === 'password' ? 'Đặt lại mật khẩu' : item ? 'Sửa tài khoản' : 'Thêm tài khoản'}
          busy={mutation.busy} error={mutation.error} onClose={() => setEditor(null)} onSubmit={save}>
          {editor.mode === 'password' ? <p className="break-words text-sm text-muted">{item?.email}</p> : (
            <>
              <label className="admin-field">Tên hiển thị
                <input name="display_name" className="field" required maxLength={120}
                  defaultValue={item?.display_name} autoFocus />
              </label>
              <label className="admin-field">Email
                <input name="email" type="email" className="field" required maxLength={254}
                  defaultValue={item?.email} autoComplete="off" />
              </label>
            </>
          )}
          {editor.mode !== 'edit' && <label className="admin-field">Mật khẩu
            <input name="password" type="password" className="field" required maxLength={256}
              autoComplete="new-password" autoFocus={editor.mode === 'password'} />
          </label>}
        </AdminModal>
      ))}
    </section>
  )
}
