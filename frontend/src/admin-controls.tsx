import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { ApiError, errorMessage, request } from './api'
import { RequestError, useViewData } from './reporting'

export type CatalogueChange<T> = { item: T; sync_pending: boolean }
type SyncState = { sync_pending: boolean }

export function useAdminMutation() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [errorCode, setErrorCode] = useState('')
  const [notice, setNotice] = useState('')

  function clear() {
    setError('')
    setErrorCode('')
    setNotice('')
  }

  async function run(operation: () => Promise<void>, message: string) {
    if (busy) return
    clear()
    setBusy(true)
    try {
      await operation()
      setNotice(message)
    } catch (failure) {
      setError(errorMessage(failure))
      if (failure instanceof ApiError) setErrorCode(failure.code)
    } finally {
      setBusy(false)
    }
  }

  return { busy, error, errorCode, notice, clear, run }
}

export function useAdminList<T>(token: string, path: string) {
  const load = useCallback(
    (signal: AbortSignal) => request<T[]>(path, { token, signal }),
    [path, token],
  )
  return useViewData(load)
}

type ListState<T> = ReturnType<typeof useAdminList<T>>
export function AdminList<T>({ list, children }: { list: ListState<T>; children: (values: T[]) => ReactNode }) {
  if (list.query.status === 'loading') return <p className="p-5 text-muted" role="status">Đang tải dữ liệu…</p>
  if (list.query.status === 'error') {
    return <RequestError message={list.query.message} onRetry={list.refresh} />
  }
  return children(list.query.data)
}

export const matchesSearch = (query: string, ...values: string[]) =>
  values.some(value => value.toLocaleLowerCase('vi').includes(query.trim().toLocaleLowerCase('vi')))

export function SearchField({ label, value, onChange }: {
  label: string
  value: string
  onChange: (value: string) => void
}) {
  return (
    <label className="grid grow gap-1 text-sm text-muted">
      {label}
      <input className="field" type="search" value={value} onChange={event => onChange(event.target.value)} />
    </label>
  )
}

export function AdminModal({ title, busy, error, onClose, onSubmit, submitLabel = 'Lưu', submitId = 'admin-editor-submit',
  submitDisabled = false, danger = false, afterError, children }: {
  title: string
  busy: boolean
  error: string
  onClose: () => void
  onSubmit: (data: FormData) => void
  submitLabel?: string
  submitId?: string
  submitDisabled?: boolean
  danger?: boolean
  afterError?: ReactNode
  children: ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const modal = dialog.current
    modal?.showModal()
    return () => modal?.close()
  }, [])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || submitDisabled) return
    onSubmit(new FormData(event.currentTarget))
  }

  return (
    <dialog ref={dialog} className="login-dialog admin-dialog" aria-labelledby="admin-dialog-title" onCancel={event => {
      event.preventDefault()
      if (!busy) onClose()
    }}>
      <form className="grid gap-5" onSubmit={submit}>
        <div className="flex items-center justify-between gap-4">
          <h2 id="admin-dialog-title">{title}</h2>
          <button type="button" className="icon-button" aria-label="Đóng" onClick={onClose} disabled={busy}>
            <X size={18} aria-hidden />
          </button>
        </div>
        <fieldset className="grid gap-4" disabled={busy}>{children}</fieldset>
        {error && <p className="notice notice-error" role="alert">{error}</p>}
        {afterError}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="button" onClick={onClose} disabled={busy}>Quay lại</button>
          <button type="submit" className={'button ' + (danger ? 'button-danger' : 'button-primary')}
            data-testid={submitId} disabled={busy || submitDisabled}>
            {busy ? 'Đang xử lý…' : submitLabel}
          </button>
        </div>
      </form>
    </dialog>
  )
}

export function SyncNotice({ token, pending, revision, onUpdate, onSynced }: {
  token: string
  pending: boolean | null
  revision: number
  onUpdate: (pending: boolean) => void
  onSynced: () => void
}) {
  const [syncing, setSyncing] = useState(false)
  const [error, setError] = useState('')
  const [statusError, setStatusError] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    request<SyncState>('/admin/catalog-sync', { token, signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) {
        setStatusError(false)
        if (!result.sync_pending) setError('')
        onUpdate(result.sync_pending)
      }
    }).catch(() => {
      if (!controller.signal.aborted) setStatusError(true)
    })
    return () => controller.abort()
  }, [onUpdate, revision, token])

  async function sync() {
    setSyncing(true)
    setError('')
    try {
      const result = await request<SyncState>('/admin/catalog-sync', { method: 'POST', token })
      setStatusError(false)
      onUpdate(result.sync_pending)
      setError(result.sync_pending ? 'Chưa đồng bộ được với PostgreSQL B.' : '')
      if (!result.sync_pending) onSynced()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setSyncing(false)
    }
  }

  if (!pending && !statusError && !error) return null
  return (
    <div className="admin-sync flex flex-wrap items-center justify-between gap-3" role="status">
      <p>{error || (pending ? 'Chờ đồng bộ danh mục sang PostgreSQL B.' : 'Chưa kiểm tra được trạng thái đồng bộ.')}</p>
      <button className="button" type="button" onClick={() => void sync()} disabled={syncing}>
        {syncing ? 'Đang đồng bộ…' : 'Thử đồng bộ lại'}
      </button>
    </div>
  )
}
