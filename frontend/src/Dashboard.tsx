import { useCallback, useState } from "react";
import { BRANCH_NAMES, dateTime, money, request, requestReport, type Branch } from "./api";
import { MissingBranches, RequestError, ScopeSelect, useViewData, type Scope } from "./reporting";

type RevenueRow = {
  branch_code: Branch;
  bookings: number;
  tickets_sold: number;
  revenue_vnd: number;
};

const NODES = [
  { key: "postgres-a", name: "PostgreSQL A", detail: "Cần Thơ" },
  { key: "postgres-b", name: "PostgreSQL B", detail: "TP. HCM" },
  { key: "redis-primary", name: "Redis Primary", detail: "Giữ ghế và cache" },
  { key: "redis-replica", name: "Redis Replica", detail: "Sao chép" },
] as const;

type NodeKey = (typeof NODES)[number]["key"];
type NodeProbe = { status: "up" | "down" | "degraded"; replication_link?: "up" | "down" };
type Health = Partial<Record<NodeKey, NodeProbe>>;

const NODE_STATUSES = {
  up: { label: "Hoạt động", color: "text-accent", dot: "bg-accent" },
  down: { label: "Gián đoạn", color: "text-rose-300", dot: "bg-rose-300" },
  degraded: { label: "Suy giảm", color: "text-amber-300", dot: "bg-amber-300" },
  unknown: { label: "Chưa xác minh", color: "text-muted", dot: "bg-muted" },
};

const count = new Intl.NumberFormat("vi-VN");

function BranchRevenue({ rows }: { rows: RevenueRow[] }) {
  const maximum = Math.max(1, ...rows.map((row) => row.revenue_vnd));
  return (
    <div className="panel grid gap-5 p-5 md:p-6">
      <h3 className="text-lg font-semibold text-white">Theo chi nhánh</h3>
      <ul className="grid gap-5">
        {rows.map((row) => (
          <li className="grid gap-2" key={row.branch_code}>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <strong className="font-medium text-white">{BRANCH_NAMES[row.branch_code]}</strong>
              <span className="font-semibold tabular-nums text-accent">{money(row.revenue_vnd)}</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-line" aria-hidden="true">
              <div
                className={row.branch_code === "CT" ? "h-full rounded-full bg-accent" : "h-full rounded-full bg-cyan-400"}
                style={{ width: `${row.revenue_vnd / maximum * 100}%` }}
              />
            </div>
            <p className="text-sm tabular-nums text-muted">{count.format(row.tickets_sold)} vé · {count.format(row.bookings)} đơn</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

function RevenueSummary({ rows }: { rows: RevenueRow[] }) {
  const totals = rows.reduce(
    (total, row) => ({
      revenue: total.revenue + row.revenue_vnd,
      tickets: total.tickets + row.tickets_sold,
      bookings: total.bookings + row.bookings,
    }),
    { revenue: 0, tickets: 0, bookings: 0 },
  );
  return (
    <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
      <div className="panel col-span-2 grid gap-2 border-accent/35 p-5 md:col-span-1">
        <dt className="text-sm font-medium text-muted">Tổng doanh thu</dt>
        <dd className="text-2xl font-bold tracking-tight tabular-nums text-accent">{money(totals.revenue)}</dd>
      </div>
      <div className="panel grid gap-2 p-5">
        <dt className="text-sm font-medium text-muted">Vé đã bán</dt>
        <dd className="text-2xl font-bold tabular-nums text-white">{count.format(totals.tickets)}</dd>
      </div>
      <div className="panel grid gap-2 p-5">
        <dt className="text-sm font-medium text-muted">Đơn xác nhận</dt>
        <dd className="text-2xl font-bold tabular-nums text-white">{count.format(totals.bookings)}</dd>
      </div>
    </dl>
  );
}

function NodeCard({ node, probe }: { node: (typeof NODES)[number]; probe?: NodeProbe }) {
  const status = NODE_STATUSES[probe?.status ?? "unknown"];
  return (
    <li className="panel grid content-start gap-2 p-4 md:p-5">
      <h3 className="font-semibold text-white">{node.name}</h3>
      <p className="text-sm text-muted">{node.detail}</p>
      <p className={`mt-2 flex items-center gap-2 text-sm font-semibold ${status.color}`}>
        <span className={`h-2 w-2 rounded-full ${status.dot}`} aria-hidden="true" />
        {status.label}
      </p>
      {node.key === "redis-replica" && probe?.replication_link && (
        <p className="text-sm text-muted">
          {probe.replication_link === "up" ? "Kết nối Primary đang mở" : "Mất kết nối Primary"}
        </p>
      )}
    </li>
  );
}

export function Dashboard({ token }: { token: string }) {
  const [scope, setScope] = useState<Scope>("all");
  const loadRevenue = useCallback((signal: AbortSignal) => {
    const params = scope === "all" ? "" : `?branch=${scope}`;
    return requestReport<RevenueRow[]>(`/reports/revenue${params}`, { token, signal });
  }, [scope, token]);
  const loadHealth = useCallback((signal: AbortSignal) => request<Health>("/health/nodes", { signal }), []);
  const revenue = useViewData(loadRevenue);
  const health = useViewData(loadHealth, 20000);

  return (
    <div className="grid min-w-0 gap-10">
      <section className="grid gap-5" aria-labelledby="revenue-title">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="grid gap-1">
            <h2 id="revenue-title" className="text-xl font-semibold text-white">Doanh thu</h2>
            <p className="text-sm text-muted">{scope === "all" ? "Tổng hợp liên chi nhánh qua FDW" : `Dữ liệu cục bộ tại ${BRANCH_NAMES[scope]}`}</p>
          </div>
          <ScopeSelect label="Phạm vi báo cáo" value={scope} onChange={setScope} />
        </div>
        {revenue.query.status === "loading" && <p className="panel p-5 text-muted" role="status">Đang tải doanh thu…</p>}
        {revenue.query.status === "error" && <RequestError message={revenue.query.message} onRetry={revenue.refresh} />}
        {revenue.query.status === "ready" && <MissingBranches branches={revenue.query.data.missing} />}
        {revenue.query.status === "ready" && (revenue.query.data.data.length ? (
          <>
            <RevenueSummary rows={revenue.query.data.data} />
            <BranchRevenue rows={revenue.query.data.data} />
          </>
        ) : <p className="panel p-5 text-muted">Chưa có đơn xác nhận trong phạm vi này.</p>)}
      </section>
      <section className="grid gap-5" aria-labelledby="node-health-title">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="grid gap-1">
            <h2 id="node-health-title" className="text-xl font-semibold text-white">Tình trạng node</h2>
            {health.query.status === "ready" && (
              <p className="text-sm text-muted">Cập nhật {dateTime(health.query.updatedAt)}</p>
            )}
          </div>
          <button
            className="button"
            type="button"
            onClick={health.refresh}
            disabled={health.query.status === "loading"}
          >
            Làm mới trạng thái
          </button>
        </div>
        {health.query.status === "loading" && <p className="text-muted" role="status">Đang kiểm tra kết nối…</p>}
        {health.query.status === "error" && <RequestError message={health.query.message} onRetry={health.refresh} />}
        <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {NODES.map((node) => <NodeCard key={node.key} node={node} probe={health.query.status === "ready" ? health.query.data[node.key] : undefined} />)}
        </ul>
      </section>
    </div>
  );
}
