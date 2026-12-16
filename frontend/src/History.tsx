import { useCallback, useState } from "react";
import { BRANCH_NAMES, dateTime, money, request, requestReport, type Branch } from "./api";
import { MissingBranches, RequestError, ScopeSelect, useViewData, type Scope } from "./reporting";

type HistoryRow = {
  booking_id: string;
  branch: Branch;
  showtime_id: string;
  movie_id: string;
  confirmed_at: string;
  paid_at: string;
  tickets_sold: number;
  amount_vnd: number;
};
type MovieTitle = { id: string; title: string };

export function History({ token }: { token: string }) {
  const [scope, setScope] = useState<Scope>("all");
  const loadHistory = useCallback((signal: AbortSignal) => {
    const params = scope === "all" ? "" : `?branch=${scope}`;
    return requestReport<HistoryRow[]>(`/bookings/history${params}`, { token, signal });
  }, [scope, token]);
  const loadTitles = useCallback(async (signal: AbortSignal) => {
    const branches: Branch[] = scope === "all" ? ["CT", "HCM"] : [scope];
    const catalogs = await Promise.allSettled(branches.map(
      (branch) => request<MovieTitle[]>(`/movies?branch=${branch}`, { signal }),
    ));
    const titles = new Map<string, string>();
    for (const [index, catalog] of catalogs.entries()) {
      if (catalog.status === "fulfilled") {
        for (const movie of catalog.value) titles.set(`${branches[index]}:${movie.id}`, movie.title);
      }
    }
    return titles;
  }, [scope]);
  const history = useViewData(loadHistory);
  const titles = useViewData(loadTitles);

  return (
    <div className="grid min-w-0 gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="text-3xl font-bold tracking-tight text-white md:text-4xl">Vé của tôi</h1>
        <ScopeSelect label="Chi nhánh lịch sử" value={scope} onChange={setScope} />
      </div>
      {history.query.status === "loading" && (
        <p className="panel p-5 text-muted" role="status">Đang tải lịch sử đặt vé…</p>
      )}
      {history.query.status === "error" && <RequestError message={history.query.message} onRetry={history.refresh} />}
      {history.query.status === "ready" && <MissingBranches branches={history.query.data.missing} />}
      {history.query.status === "ready" && (history.query.data.data.length ? (
        <ul className="grid gap-3" aria-label="Đơn đã xác nhận">
          {history.query.data.data.map((booking) => {
            const title = titles.query.status === "ready"
              ? titles.query.data.get(`${booking.branch}:${booking.movie_id}`)
              : undefined;
            return (
              <li
                className="panel grid gap-4 p-5 sm:grid-cols-[minmax(0,1fr)_auto] sm:p-6"
                key={booking.booking_id}
                data-testid={`history-booking-${booking.booking_id}`}
              >
                <div className="grid min-w-0 gap-2">
                  <h2 className="text-lg font-semibold text-white">{title || "Vé xem phim"}</h2>
                  <p className="text-sm text-muted">
                    {BRANCH_NAMES[booking.branch]} · {dateTime(booking.confirmed_at)}
                  </p>
                  <details className="text-sm text-muted">
                    <summary className="w-fit cursor-pointer font-medium text-accent">Mã đơn</summary>
                    <code className="mt-2 block break-all">{booking.booking_id}</code>
                  </details>
                </div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line pt-3 sm:flex-col sm:items-end sm:border-0 sm:pt-0">
                  <span className="text-lg font-semibold tabular-nums text-accent">{money(booking.amount_vnd)}</span>
                  <span className="text-sm text-muted">{booking.tickets_sold} vé</span>
                  <span className="text-sm font-medium text-accent">Đã xác nhận</span>
                </div>
              </li>
            );
          })}
        </ul>
      ) : <p className="panel p-5 text-muted">Chưa có vé đã xác nhận trong phạm vi này.</p>)}
    </div>
  );
}
