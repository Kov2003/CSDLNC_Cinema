import { useEffect, useState } from "react";
import { BRANCH_NAMES, errorMessage, type Branch } from "./api";

export type Scope = Branch | "all";

type Query<T> =
  | { status: "loading" }
  | { status: "ready"; data: T; updatedAt: string }
  | { status: "error"; message: string };

export function useViewData<T>(load: (signal: AbortSignal) => Promise<T>, interval = 0) {
  const [version, setVersion] = useState(0);
  const [result, setResult] = useState<{ load: typeof load; version: number; query: Query<T> }>();

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function update() {
      try {
        const data = await load(controller.signal);
        if (controller.signal.aborted) return;
        setResult({ load, version, query: { status: "ready", data, updatedAt: new Date().toISOString() } });
      } catch (error) {
        if (controller.signal.aborted) return;
        const message = errorMessage(error);
        setResult({ load, version, query: { status: "error", message } });
      }
      if (interval) timer = setTimeout(update, interval);
    }

    void update();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [load, version, interval]);

  const query: Query<T> = result?.load === load && result.version === version
    ? result.query
    : { status: "loading" };
  const refresh = () => setVersion((current) => current + 1);
  return { query, refresh };
}

export function ScopeSelect({ label, value, onChange }: {
  label: string;
  value: Scope;
  onChange: (scope: Scope) => void;
}) {
  return (
    <label className="flex min-w-48 flex-col gap-2 text-sm font-medium text-muted">
      {label}
      <select className="field" value={value} onChange={(event) => onChange(event.target.value as Scope)}>
        <option value="all">Toàn hệ thống</option>
        <option value="CT">{BRANCH_NAMES.CT}</option>
        <option value="HCM">{BRANCH_NAMES.HCM}</option>
      </select>
    </label>
  );
}

export function MissingBranches({ branches }: { branches: Branch[] }) {
  if (!branches.length) return null;
  const names = branches.map((branch) => BRANCH_NAMES[branch]).join(", ");
  return (
    <p className="notice notice-warning" role="status">
      Thiếu dữ liệu chi nhánh {names}: node PostgreSQL của chi nhánh đang mất kết nối. Số liệu dưới đây
      chỉ gồm các chi nhánh còn lại.
    </p>
  );
}

export function RequestError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="notice notice-error flex flex-wrap items-center justify-between gap-3" role="alert">
      <p>{message}</p>
      <button type="button" className="button" onClick={onRetry}>Thử lại</button>
    </div>
  );
}
