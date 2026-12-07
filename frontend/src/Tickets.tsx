import { useEffect, useState } from 'react'
import { CalendarDays, Check, Clock3, Film, MapPin, RefreshCw, Ticket, X } from 'lucide-react'
import { ApiError, BRANCH_NAMES, dateTime, errorMessage, money, request } from './api'
import type { Branch, Cinema, Hold, Movie, Receipt, Seat, SeatMap, Session, Showtime } from './api'

type PendingHold = { hold: Hold; key: string; attempted: boolean }
type Catalog = { movies: Movie[]; cinemas: Cinema[]; shows: Showtime[] }
type Props = {
  session: Session | null
  catalogueRevision: number
  onLogin: () => void
  onHistory: () => void
  onUnauthorized: (error: unknown) => void
}

const holdStorage = (account: string) => `cinemabooking.hold.${account}`
const seatLabel = (seat: Seat) => `${seat.row_label}${seat.seat_number}`
const keyOf = (show: Showtime) => show.showtime_id
const statusLabels = { AVAILABLE: 'Trống', HELD: 'Đang giữ', BOOKED: 'Đã bán' }
const timeFormat = new Intl.DateTimeFormat('vi-VN', {
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Asia/Ho_Chi_Minh',
})
const dayFormat = new Intl.DateTimeFormat('vi-VN', {
  weekday: 'short', day: 'numeric', month: 'numeric', timeZone: 'Asia/Ho_Chi_Minh',
})

function confirmationKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const digits = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
  return [digits.slice(0, 8), digits.slice(8, 12), digits.slice(12, 16), digits.slice(16, 20), digits.slice(20)].join('-')
}

function readHold(owner: string | undefined): PendingHold | null {
  if (!owner) return null
  try {
    const value = JSON.parse(sessionStorage.getItem(holdStorage(owner)) ?? 'null') as PendingHold | null
    return value?.hold.hold_id && value.key ? value : null
  } catch {
    return null
  }
}

export function Tickets({ session, catalogueRevision, onLogin, onHistory, onUnauthorized }: Props) {
  const owner = session?.user.id
  const [active, setActive] = useState(() => readHold(owner))
  const [branch, setBranch] = useState<Branch>(active?.hold.branch ?? 'CT')
  const [showId, setShowId] = useState(active?.hold.showtime_id ?? '')
  const [movieId, setMovieId] = useState('')
  const [cinemaId, setCinemaId] = useState('')
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [catalogError, setCatalogError] = useState('')
  const [map, setMap] = useState<SeatMap | null>(null)
  const [mapError, setMapError] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  const [receipt, setReceipt] = useState<Receipt | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [reloadCatalog, setReloadCatalog] = useState(0)
  const [now, setNow] = useState(Date.now)
  const visibleShows = catalog?.shows.filter(show =>
    (!movieId || show.movie_id === movieId) && (!cinemaId || show.cinema_id === cinemaId)) ?? []
  const currentId = active?.hold.showtime_id
    ?? (visibleShows.some(show => keyOf(show) === showId) ? showId : visibleShows[0]?.showtime_id)
  const currentShow = catalog?.shows.find(show => keyOf(show) === currentId)
  const currentMap = map?.showtime_id === currentId && map?.branch === branch ? map : null
  const currentSeats = currentMap?.seats ?? []
  const chosenIds = active?.hold.seat_ids ?? selected
  const chosenSeats = currentSeats.filter(seat => chosenIds.includes(seat.seat_id))
  const total = chosenSeats.reduce((sum, seat) => sum + seat.price_vnd, 0)
  const seconds = active ? Math.max(0, Math.ceil((Date.parse(active.hold.expires_at) - now) / 1000)) : 0
  const countdown = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`

  useEffect(() => {
    const stored = readHold(owner)
    setActive(stored)
    setReceipt(null)
    if (stored) {
      setBranch(stored.hold.branch)
      setShowId(stored.hold.showtime_id)
      setSelected([])
    }
  }, [owner])

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    const query = `?branch=${branch}`
    setCatalog(null)
    setCatalogError('')
    Promise.all([
      request<Movie[]>('/movies' + query, options),
      request<Cinema[]>('/cinemas' + query, options),
      request<Showtime[]>('/showtimes' + query, options),
    ]).then(([movies, cinemas, shows]) => {
      if (!controller.signal.aborted) setCatalog({ movies, cinemas, shows })
    }).catch(error => {
      if (!controller.signal.aborted) setCatalogError(errorMessage(error))
    })
    return () => controller.abort()
  }, [branch, catalogueRevision, reloadCatalog])

  useEffect(() => {
    if (catalogueRevision) setSelected([])
  }, [catalogueRevision])

  useEffect(() => {
    if (!currentId) return
    const controller = new AbortController()
    let loading = false
    setMapError('')
    const load = async () => {
      if (loading) return
      loading = true
      try {
        const value = await request<SeatMap>(`/showtimes/${currentId}/seats?branch=${branch}`, { signal: controller.signal })
        if (!controller.signal.aborted) {
          setMap(value)
          setMapError('')
        }
      } catch (error) {
        if (!controller.signal.aborted) setMapError(errorMessage(error))
      } finally {
        loading = false
      }
    }
    void load()
    const timer = window.setInterval(load, 5000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [currentId, branch, catalogueRevision, refresh])

  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => setNow(Date.now()), 250)
    return () => window.clearInterval(timer)
  }, [active])

  function saveHold(value: PendingHold | null) {
    if (!owner) return
    if (value) sessionStorage.setItem(holdStorage(owner), JSON.stringify(value))
    else sessionStorage.removeItem(holdStorage(owner))
    setActive(value)
  }

  function clearDraft() {
    setSelected([])
    setError('')
    setNotice('')
    setReceipt(null)
  }

  function changeBranch(value: Branch) {
    if (value === branch) return
    clearDraft()
    setCatalog(null)
    setMovieId('')
    setCinemaId('')
    setShowId('')
    setBranch(value)
  }

  function toggleSeat(seat: Seat) {
    setError('')
    setNotice('')
    setReceipt(null)
    if (selected.includes(seat.seat_id)) setSelected(selected.filter(id => id !== seat.seat_id))
    else if (selected.length >= 8) setError('Mỗi lượt giữ tối đa 8 ghế.')
    else setSelected([...selected, seat.seat_id])
  }

  async function submitHold() {
    if (!session) { onLogin(); return }
    if (!currentId || !selected.length || busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const key = confirmationKey()
      const hold = await request<Hold>('/holds', {
        token: session.access_token,
        method: 'POST',
        body: JSON.stringify({ branch, showtime_id: currentId, seat_ids: selected }),
      })
      setNow(Date.now())
      saveHold({ hold, key, attempted: false })
      setReceipt(null)
    } catch (error) {
      onUnauthorized(error)
      setError(errorMessage(error))
      if (error instanceof ApiError && error.status === 409) setSelected([])
    } finally {
      setRefresh(value => value + 1)
      setBusy(false)
    }
  }

  async function finish(confirm: boolean) {
    if (!active || !session || busy) return
    setBusy(true)
    setError('')
    setNotice('')
    const { hold, key } = active
    try {
      if (confirm) {
        saveHold({ ...active, attempted: true })
        const result = await request<Receipt>('/bookings/confirm', {
          token: session.access_token,
          method: 'POST',
          headers: { 'Idempotency-Key': key },
          body: JSON.stringify({ branch: hold.branch, hold_id: hold.hold_id }),
        })
        setReceipt(result)
      } else {
        await request(`/holds/${hold.hold_id}?branch=${hold.branch}`, {
          method: 'DELETE', token: session.access_token,
        })
        setNotice('Đã hủy lượt giữ ghế.')
      }
      saveHold(null)
      setSelected([])
    } catch (error) {
      onUnauthorized(error)
      setError(errorMessage(error))
      if (error instanceof ApiError && ['HOLD_EXPIRED', 'HOLD_CANCELED', 'HOLD_NOT_FOUND'].includes(error.code)) {
        saveHold(null)
        setSelected([])
      }
    } finally {
      setRefresh(value => value + 1)
      setBusy(false)
    }
  }

  const rows = new Map<string, Seat[]>()
  for (const seat of currentSeats) {
    const row = rows.get(seat.row_label) ?? []
    row.push(seat)
    rows.set(seat.row_label, row)
  }
  const movie = catalog?.movies.find(movie => movie.id === movieId)

  return (
    <>
      <section className="hero">
        <div className="hero-copy">
          <h1>Đặt vé xem phim</h1>
          <p>Chọn suất chiếu và giữ chỗ cho buổi xem phim của bạn.</p>
        </div>
        <div className="branch-control" aria-label="Chi nhánh">
          <MapPin size={19} aria-hidden />
          <span>Chi nhánh</span>
          {(Object.keys(BRANCH_NAMES) as Branch[]).map(code => (
            <button key={code} aria-pressed={branch === code} disabled={Boolean(active) || busy} onClick={() => changeBranch(code)}>
              {BRANCH_NAMES[code]}
            </button>
          ))}
        </div>
      </section>

      <div className="booking-layout">
        <section className="panel schedule" aria-labelledby="schedule-title">
          <h2 id="schedule-title"><CalendarDays size={19} aria-hidden /> Suất chiếu</h2>
          <div className="filter-fields">
            <label>Phim<select className="field" value={movieId} disabled={Boolean(active) || busy} onChange={event => { clearDraft(); setMovieId(event.target.value) }}>
              <option value="">Tất cả phim</option>
              {catalog?.movies.map(movie => <option key={movie.id} value={movie.id}>{movie.title}</option>)}
            </select></label>
            <label>Rạp<select className="field" value={cinemaId} disabled={Boolean(active) || busy} onChange={event => { clearDraft(); setCinemaId(event.target.value) }}>
              <option value="">Tất cả rạp</option>
              {catalog?.cinemas.map(cinema => <option key={cinema.id} value={cinema.id}>{cinema.name}</option>)}
            </select></label>
          </div>
          {movie && <details className="movie-details"><summary>Thông tin phim · {movie.duration_minutes} phút</summary><p>{movie.synopsis}</p></details>}
          {catalogError ? <div className="grid gap-2"><p className="notice notice-error" role="alert">{catalogError}</p>
            <button className="button" onClick={() => setReloadCatalog(value => value + 1)}>Thử lại</button></div>
            : !catalog ? <p className="text-muted" role="status">Đang tải suất chiếu…</p>
              : !visibleShows.length ? <p className="text-muted">Chưa có suất chiếu phù hợp.</p> : (
                <div className="show-list">
                  {visibleShows.map(show => (
                    <button className="show" key={keyOf(show)} data-testid={`showtime-${keyOf(show)}`}
                      aria-pressed={currentId === keyOf(show)} disabled={Boolean(active) || busy}
                      onClick={() => { if (currentId !== keyOf(show)) { clearDraft(); setShowId(keyOf(show)) } }}>
                      <span className="show-time">
                        <strong>{timeFormat.format(new Date(show.starts_at))}</strong>
                        <small>{dayFormat.format(new Date(show.starts_at))}</small>
                      </span>
                      <span className="show-details"><strong>{show.movie_title}</strong><small>{show.cinema_name} · {show.room_name}</small></span>
                    </button>
                  ))}
                </div>
              )}
        </section>

        <section className="panel seat-panel" aria-labelledby="seats-title">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 id="seats-title"><Film size={19} aria-hidden /> Sơ đồ ghế</h2>
              {currentShow && <p className="panel-meta">{currentShow.movie_title} · {currentShow.room_name}</p>}
            </div>
            <button className="icon-button" aria-label="Cập nhật sơ đồ ghế" title="Cập nhật sơ đồ ghế"
              disabled={!currentId} onClick={() => setRefresh(value => value + 1)}><RefreshCw size={17} aria-hidden /></button>
          </div>
          {mapError && <p className="notice notice-error" role="alert">{mapError}</p>}
          {!currentId ? <p className="map-empty">Chọn một suất chiếu để xem ghế.</p>
            : !currentMap && !mapError ? <p className="map-empty" role="status">Đang tải sơ đồ ghế…</p> : currentMap && (
              <>
                {!currentMap.redis_available && <p className="notice notice-error">Dịch vụ giữ ghế đang gián đoạn.</p>}
                <div className="screen"><span>MÀN HÌNH</span></div>
                <div className="seat-grid">
                  {[...rows].map(([label, seats]) => (
                    <div className="seat-row" key={label}>
                      <span className="row-label" aria-hidden>{label}</span>
                      {seats.map(seat => {
                        const chosen = chosenIds.includes(seat.seat_id)
                        const status = chosen ? 'selected' : seat.status.toLowerCase()
                        return (
                          <button className={`seat seat-${status}`} type="button" key={seat.seat_id}
                            data-testid={`seat-${seat.seat_id}`}
                            aria-label={`Ghế ${seatLabel(seat)} · ${chosen ? 'Đã chọn' : statusLabels[seat.status]}`}
                            aria-pressed={chosen}
                            title={`Ghế ${seatLabel(seat)} · ${money(seat.price_vnd)}`}
                            disabled={Boolean(active) || busy || (!chosen && (!seat.can_hold || Boolean(mapError)))}
                            onClick={() => toggleSeat(seat)}>
                            {seat.status === 'BOOKED' && !chosen ? <X size={16} aria-hidden /> : seat.seat_number}
                          </button>
                        )
                      })}
                      <span className="row-label" aria-hidden>{label}</span>
                    </div>
                  ))}
                </div>
                {!currentSeats.length && <p className="text-center text-muted">Suất chiếu chưa có sơ đồ ghế.</p>}
                <div className="legend" aria-label="Chú thích trạng thái ghế">
                  <span><i className="seat-available" /> Trống</span>
                  <span><i className="seat-selected" /> Đã chọn</span>
                  <span><i className="seat-held" /> Đang giữ</span>
                  <span><i className="seat-booked" /> Đã bán</span>
                </div>
              </>
            )}
        </section>

        <section className="panel order" aria-labelledby="order-title">
          <h2 id="order-title"><Ticket size={19} aria-hidden /> Vé của bạn</h2>
          {currentShow && <div className="order-show"><strong>{currentShow.movie_title}</strong>
            <p>{dateTime(currentShow.starts_at)}</p><p>{currentShow.cinema_name}</p></div>}
          <div className="order-line"><span>Ghế đã chọn</span><strong>{chosenSeats.length ? chosenSeats.map(seatLabel).join(', ') : chosenIds.length ? `${chosenIds.length} ghế` : 'Chưa chọn'}</strong></div>
          <div className="order-line order-total"><span>Tổng cộng</span><strong>{chosenSeats.length === chosenIds.length ? money(total) : 'Đang tải…'}</strong></div>
          {error && <p className="notice notice-error" role="alert">{error}</p>}
          {notice && <p className="notice" role="status">{notice}</p>}
          {receipt && <div className="receipt" data-testid="booking-success" role="status">
            <strong><Check size={19} aria-hidden /> Đặt vé thành công</strong>
            <p>{money(receipt.total_vnd)} · {receipt.seat_ids.length} vé</p>
            <button className="button" onClick={onHistory}>Xem vé của tôi</button>
          </div>}
          {active ? (
            <>
              <div className="hold-timer"><span><Clock3 size={18} aria-hidden /> {seconds ? 'Thời gian giữ ghế' : 'Lượt giữ đã hết hạn'}</span><strong>{countdown}</strong></div>
              {(seconds > 0 || active.attempted) && <button className="button button-primary" data-testid="confirm-submit"
                disabled={busy} onClick={() => void finish(true)}>{active.attempted ? 'Kiểm tra lại đơn vé' : 'Xác nhận đặt vé'}</button>}
              {seconds > 0 && !active.attempted ? <button className="button" disabled={busy} onClick={() => void finish(false)}>Hủy giữ ghế</button>
                : !active.attempted && <button className="button" onClick={() => { saveHold(null); clearDraft(); setRefresh(value => value + 1) }}>Chọn lại ghế</button>}
            </>
          ) : <button className="button button-primary" data-testid="hold-submit"
            disabled={busy || !selected.length || !currentMap?.redis_available || Boolean(mapError)}
            onClick={() => void submitHold()}><Ticket size={17} aria-hidden /> {busy ? 'Đang giữ ghế…' : 'Giữ ghế'}</button>}
        </section>
      </div>
    </>
  )
}
