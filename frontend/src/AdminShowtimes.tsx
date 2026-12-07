import { useState } from 'react'
import { CalendarDays, Plus } from 'lucide-react'
import { BRANCH_NAMES, dateTime, money, request, type Branch, type Showtime } from './api'
import { AdminList, AdminModal, matchesSearch, SearchField, useAdminList, useAdminMutation } from './admin-controls'
import type { AdminMovie } from './AdminCatalogue'

type AdminShowtime = Showtime & {
  room_id: string
  canceled_at: string | null
  price_vnd: number | null
  seat_count: number
  held_count: number
  booked_count: number
  editable: boolean
}
type Room = { id: string; cinema_id: string; cinema_name: string; name: string; seat_count: number }
type ShowFilter = 'upcoming' | 'past' | 'canceled' | 'all'
type ShowEditor = { mode: 'create' } | { mode: 'edit' | 'cancel'; item: AdminShowtime }
type MovieFilter = Pick<AdminMovie, 'id' | 'title'>

const vietnamFields = new Intl.DateTimeFormat('sv-SE', {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Ho_Chi_Minh',
  hourCycle: 'h23',
})
const localInput = (value: string | number) => vietnamFields.format(new Date(value)).replace(' ', 'T')
const zonedInput = (value: string) => value ? value + '+07:00' : ''

function ShowtimeEditor({ item, movieFilter, rooms, movies, branch, busy, error, onClose, onSave }: {
  item?: AdminShowtime
  movieFilter: MovieFilter | null
  rooms: Room[]
  movies: AdminMovie[]
  branch: Branch
  busy: boolean
  error: string
  onClose: () => void
  onSave: (data: FormData) => void
}) {
  const [cinema, setCinema] = useState(item?.cinema_id ?? '')
  const [room, setRoom] = useState(item?.room_id ?? '')
  const activeMovies = movies.filter(movie => movie.is_active)
  const [movie, setMovie] = useState(item?.movie_id ?? (
    activeMovies.some(item => item.id === movieFilter?.id) ? movieFilter?.id ?? '' : ''
  ))
  const [start, setStart] = useState(item ? localInput(item.starts_at) : '')
  const assignedRoom = rooms.find(candidate => candidate.id === room)
  const chosenMovie = activeMovies.find(candidate => candidate.id === movie)
  const cinemas = [...new Map(rooms.map(room => [room.cinema_id, room.cinema_name])).entries()]
  const durationMs = item && item.movie_id === movie
    ? Date.parse(item.ends_at) - Date.parse(item.starts_at)
    : (chosenMovie?.duration_minutes ?? 0) * 60_000
  const startsAt = item && localInput(item.starts_at) === start ? item.starts_at : zonedInput(start)
  const endsAt = chosenMovie && start ? Date.parse(startsAt) + durationMs : NaN
  const canSave = Boolean(assignedRoom && assignedRoom.seat_count && chosenMovie && start)

  return (
    <AdminModal title={item ? 'Sửa suất chiếu' : 'Thêm suất chiếu'} busy={busy} error={error} onClose={onClose}
      onSubmit={onSave} submitDisabled={!canSave}>
      <p className="text-sm text-muted">{BRANCH_NAMES[branch]}</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="admin-field">Rạp
          <select name="cinema_id" className="field" value={cinema} required
            onChange={event => { setCinema(event.target.value); setRoom('') }}>
            <option value="">Chọn rạp</option>
            {cinemas.map(([id, name]) => <option value={id} key={id}>{name}</option>)}
          </select>
        </label>
        <label className="admin-field">Phòng
          <select name="room_id" className="field" required disabled={!cinema} value={room}
            onChange={event => setRoom(event.target.value)}>
            <option value="">Chọn phòng</option>
            {rooms.filter(room => room.cinema_id === cinema).map(room => (
              <option value={room.id} key={room.id} disabled={!room.seat_count}>{room.name} · {room.seat_count} ghế</option>
            ))}
          </select>
        </label>
      </div>
      <label className="admin-field">Phim
        <select name="movie_id" className="field" required value={movie} onChange={event => setMovie(event.target.value)}>
          <option value="">Chọn phim</option>
          {activeMovies.map(movie => <option value={movie.id} key={movie.id}>{movie.title}</option>)}
        </select>
      </label>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="admin-field">Bắt đầu (giờ Việt Nam)
          <input name="starts_at" className="field" required type="datetime-local" min={localInput(Date.now())}
            value={start} onChange={event => setStart(event.target.value)} />
        </label>
        <label className="admin-field">Giá vé (₫)
          <input name="price_vnd" className="field" required type="number" min={1} max={999999999999}
            step={1} defaultValue={item?.price_vnd ?? undefined} />
        </label>
      </div>
      {Number.isFinite(endsAt) && <p className="text-sm text-muted">Kết thúc dự kiến {dateTime(new Date(endsAt).toISOString())}</p>}
    </AdminModal>
  )
}

export function AdminShowtimes({ token, movieFilter, onClearMovie, onChanged }: {
  token: string
  movieFilter: MovieFilter | null
  onClearMovie: () => void
  onChanged: () => void
}) {
  const [branch, setBranch] = useState<Branch>('CT')
  const [filter, setFilter] = useState<ShowFilter>('upcoming')
  const [query, setQuery] = useState('')
  const [day, setDay] = useState('')
  const [editor, setEditor] = useState<ShowEditor | null>(null)
  const list = useAdminList<AdminShowtime>(token, '/admin/showtimes?branch=' + branch)
  const rooms = useAdminList<Room>(token, '/admin/rooms?branch=' + branch)
  const movies = useAdminList<AdminMovie>(token, '/admin/movies')
  const mutation = useAdminMutation()
  const item = editor && editor.mode !== 'create' ? editor.item : undefined

  function open(value: ShowEditor) {
    mutation.clear()
    setEditor(value)
  }

  function save(data: FormData) {
    if (!editor) return
    const create = editor.mode === 'create'
    const cancel = editor.mode === 'cancel'
    const path = '/admin/showtimes' + (item ? '/' + item.showtime_id : '') + '?branch=' + branch
    const start = String(data.get('starts_at') ?? '')
    const payload = cancel ? undefined : {
      room_id: data.get('room_id'),
      movie_id: data.get('movie_id'),
      starts_at: item && localInput(item.starts_at) === start ? item.starts_at : zonedInput(start),
      price_vnd: Number(data.get('price_vnd')),
    }
    void mutation.run(async () => {
      await request<AdminShowtime>(path, {
        token, method: cancel ? 'DELETE' : create ? 'POST' : 'PATCH',
        body: payload === undefined ? undefined : JSON.stringify(payload),
      })
      setEditor(null)
      list.refresh()
      onChanged()
    }, cancel ? 'Đã hủy suất chiếu.' : create ? 'Đã thêm suất chiếu.' : 'Đã cập nhật suất chiếu.')
  }

  return (
    <section className="panel admin-section" aria-labelledby="admin-showtimes-heading">
      <div className="admin-section-heading">
        <h2 id="admin-showtimes-heading"><CalendarDays size={20} aria-hidden /> Lịch chiếu theo chi nhánh</h2>
        <button type="button" className="button button-primary" data-testid="admin-add-showtime"
          onClick={() => open({ mode: 'create' })}
          disabled={rooms.query.status !== 'ready' || movies.query.status !== 'ready'}>
          <Plus size={17} aria-hidden /> Thêm suất chiếu
        </button>
      </div>
      <div className="admin-filters">
        <label className="admin-field">Chi nhánh
          <select className="field" value={branch} onChange={event => {
            mutation.clear()
            setBranch(event.target.value as Branch)
          }}>
            <option value="CT">{BRANCH_NAMES.CT}</option>
            <option value="HCM">{BRANCH_NAMES.HCM}</option>
          </select>
        </label>
        <SearchField label="Tìm theo phim, rạp hoặc phòng" value={query} onChange={setQuery} />
        <label className="admin-field">Ngày chiếu
          <input className="field" type="date" value={day} onChange={event => setDay(event.target.value)} />
        </label>
        <label className="admin-field">Trạng thái
          <select className="field" value={filter} onChange={event => setFilter(event.target.value as ShowFilter)}>
            <option value="upcoming">Sắp chiếu</option>
            <option value="past">Đã bắt đầu</option>
            <option value="canceled">Đã hủy</option>
            <option value="all">Tất cả trạng thái</option>
          </select>
        </label>
      </div>
      {movieFilter && <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <p className="text-sm text-muted">Đang lọc phim <strong className="text-white">{movieFilter.title}</strong></p>
        <button className="button" onClick={onClearMovie}>Bỏ lọc phim</button>
      </div>}
      {mutation.notice && <p className="notice" role="status">{mutation.notice}</p>}
      {rooms.query.status === 'error' && <AdminList list={rooms}>{() => null}</AdminList>}
      {movies.query.status === 'error' && <AdminList list={movies}>{() => null}</AdminList>}
      <AdminList list={list}>{shows => {
        const now = Date.now()
        const visible = shows.filter(show => {
          const status = show.canceled_at ? 'canceled' : Date.parse(show.starts_at) > now ? 'upcoming' : 'past'
          return (filter === 'all' || status === filter)
            && (!day || localInput(show.starts_at).startsWith(day))
            && (!movieFilter || show.movie_id === movieFilter.id)
            && matchesSearch(query, show.movie_title, show.cinema_name, show.room_name)
        })
        if (!visible.length) return <p className="p-4 text-muted">Không có suất chiếu phù hợp.</p>
        return <ul className="admin-list">{visible.map(show => {
          const upcoming = Date.parse(show.starts_at) > now && !show.canceled_at
          return (
            <li className="admin-row" key={show.showtime_id} data-testid={'admin-showtime-' + show.showtime_id}>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <strong className="break-words">{show.movie_title}</strong>
                  <span className={'admin-status' + (upcoming ? ' is-active' : '')}>
                    {show.canceled_at ? 'Đã hủy' : upcoming ? 'Sắp chiếu' : 'Đã bắt đầu'}
                  </span>
                </div>
                <p className="mt-1 text-sm text-muted">{dateTime(show.starts_at)} · {show.cinema_name} · {show.room_name}</p>
                <p className="mt-1 text-sm text-muted">
                  {show.price_vnd === null ? '' : money(show.price_vnd) + ' · '}
                  {show.seat_count} ghế · {show.held_count} đang giữ · {show.booked_count} đã bán
                </p>
              </div>
              {!show.canceled_at && <div className="admin-actions">
                <button type="button" className="button"
                  disabled={!show.editable || rooms.query.status !== 'ready' || movies.query.status !== 'ready'}
                  onClick={() => open({ mode: 'edit', item: show })}>Sửa</button>
                <button type="button" className="button" disabled={!show.editable}
                  onClick={() => open({ mode: 'cancel', item: show })}>Hủy suất</button>
              </div>}
            </li>
          )
        })}</ul>
      }}</AdminList>
      {editor && (editor.mode === 'cancel' ? (
        <AdminModal title="Hủy suất chiếu" busy={mutation.busy} error={mutation.error} onClose={() => setEditor(null)}
          onSubmit={save} submitId="admin-confirm-submit" submitLabel="Hủy suất" danger>
          <p className="text-sm text-muted">
            Hủy suất <strong className="text-white">{editor.item.movie_title}</strong> lúc {dateTime(editor.item.starts_at)} tại {editor.item.cinema_name}?
          </p>
        </AdminModal>
      ) : rooms.query.status === 'ready' && movies.query.status === 'ready' && (
        <ShowtimeEditor item={item} movieFilter={movieFilter} rooms={rooms.query.data} movies={movies.query.data} branch={branch}
          busy={mutation.busy} error={mutation.error} onClose={() => setEditor(null)} onSave={save} />
      ))}
    </section>
  )
}
