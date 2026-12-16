export type Branch = 'CT' | 'HCM'
export const BRANCH_NAMES: Record<Branch, string> = { CT: 'Cần Thơ', HCM: 'TP. Hồ Chí Minh' }

export type Account = { id: string; email: string; display_name: string; role: 'CUSTOMER' | 'ADMIN' }
export type Session = { access_token: string; expires_in: number; user: Account }
export type Movie = { id: string; title: string; synopsis: string; duration_minutes: number }
export type Cinema = { id: string; branch: Branch; name: string; address: string }
export type Showtime = {
  showtime_id: string
  branch: Branch
  cinema_id: string
  cinema_name: string
  room_name: string
  movie_id: string
  movie_title: string
  starts_at: string
  ends_at: string
}
export type Seat = {
  seat_id: string
  row_label: string
  seat_number: number
  price_vnd: number
  status: 'AVAILABLE' | 'HELD' | 'BOOKED'
  hold_expires_at: string | null
  can_hold: boolean
}
export type SeatMap = { showtime_id: string; branch: Branch; redis_available: boolean; seats: Seat[] }
export type Hold = { hold_id: string; branch: Branch; showtime_id: string; seat_ids: string[]; expires_at: string }
export type Receipt = {
  booking_id: string
  hold_id: string
  branch: Branch
  showtime_id: string
  seat_ids: string[]
  total_vnd: number
  confirmed_at: string
  redis_cleanup_pending: boolean
}

const currency = new Intl.NumberFormat('vi-VN', { style: 'currency', currency: 'VND' })
const fullDate = new Intl.DateTimeFormat('vi-VN', {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'Asia/Ho_Chi_Minh',
})
export const money = (value: number) => currency.format(value)
export const dateTime = (value: string) => fullDate.format(new Date(value))
export const errorMessage = (error: unknown) => error instanceof Error ? error.message : 'Yêu cầu chưa hoàn tất.'

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message)
  }
}

type RequestOptions = RequestInit & { token?: string }
export type Report<T> = { data: T; missing: Branch[] }

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return (await send<T>(path, options)).data
}

/** Cross-branch report: `missing` lists branches whose node did not answer, so `data` covers only the rest. */
export async function requestReport<T>(path: string, options: RequestOptions = {}): Promise<Report<T>> {
  const { data, response } = await send<T>(path, options)
  const header = response.headers.get('X-Missing-Branches') ?? ''
  const missing = header.split(',').filter((code): code is Branch => code in BRANCH_NAMES)
  return { data, missing }
}

async function send<T>(path: string, options: RequestOptions): Promise<{ data: T; response: Response }> {
  const { token, ...init } = options
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const base = (import.meta.env.VITE_API_BASE || '/api').replace(/\/$/, '')
  let response: Response
  try {
    response = await fetch(base + path, { ...init, headers })
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw new ApiError(0, 'NETWORK_ERROR', 'Chưa kết nối được API. Vui lòng thử lại.')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) {
    throw new ApiError(response.status, data?.detail?.code ?? 'REQUEST_FAILED',
      data?.detail?.message ?? 'Dịch vụ chưa sẵn sàng. Vui lòng thử lại.')
  }
  return { data: data as T, response }
}
