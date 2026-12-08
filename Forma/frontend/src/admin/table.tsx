import { ReactNode, useEffect, useState } from "react";
import { api } from "../api";
import { Icon, Select } from "../ui";

export type Row = { id: number; archived_at: string | null };
export type Page<T> = { items: T[]; page: number; total: number; size: number };
export type Column<T> = { title: string; sort?: string; cell: (row: T) => ReactNode };
export type Filter = { key: string; title: string; options: [string, string][] };

type Props<T> = {
  endpoint: string;
  placeholder: string;
  columns: Column<T>[];
  filters: Filter[];
  revision: number;
  open: (id: number) => void;
};

export function AdminTable<T extends Row>({ endpoint, placeholder, columns, filters, revision, open }: Props<T>) {
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const [filtersValues, setFilters] = useState<Record<string, string>>({});
  const [sort, setSort] = useState({ key: "id", direction: "desc" });
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(10);
  const [data, setData] = useState<Page<T>>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const query = input.trim();
    if (query === search) return;
    const timer = window.setTimeout(() => {
      setSearch(query);
      setPage(1);
    }, 240);
    return () => window.clearTimeout(timer);
  }, [input, search]);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({
      q: search, sort: sort.key, direction: sort.direction, page: String(page), size: String(size),
      ...Object.fromEntries(Object.entries(filtersValues).filter(([, value]) => value !== "")),
    });
    setLoading(true);
    setError("");
    api<Page<T>>(endpoint + "?" + params, "GET", undefined, controller.signal)
      .then(setData)
      .catch((cause) => { if (!controller.signal.aborted) setError(cause.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [endpoint, search, filtersValues, sort, page, size, revision, retry]);

  const filterList: Filter[] = [...filters, {
    key: "archive", title: "Архив", options: [["current", "Текущие"], ["archived", "В архиве"], ["all", "Все записи"]],
  }];
  const currentPage = data?.page ?? 1;
  const total = data?.total ?? 0;
  const pageSize = data?.size ?? size;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));

  function changeSort(key: string) {
    setSort({ key, direction: key === sort.key && sort.direction === "asc" ? "desc" : "asc" });
    setPage(1);
  }

  return (
    <section className="adminTablePanel" aria-label="Список записей">
      <div className="adminFilters">
        <label className="adminSearch field">
          <span>Поиск</span>
          <span className="adminSearchInput">
            <Icon name="search" size={17} />
            <input type="search" value={input} placeholder={placeholder} onChange={(e) => setInput(e.target.value)} />
          </span>
        </label>
        {filterList.map((filter) => (
          <label className="field" key={filter.key}>
            {filter.title}
            <Select value={filtersValues[filter.key] ?? filter.options[0][0]} onChange={(e) => {
              setFilters({ ...filtersValues, [filter.key]: e.target.value });
              setPage(1);
            }}>
              {filter.options.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
            </Select>
          </label>
        ))}
      </div>
      {error ? (
        <div className="adminTableMessage" role="status">
          <p>{error}</p><button onClick={() => setRetry(retry + 1)}>Повторить</button>
        </div>
      ) : (
        <div className="adminTableScroll" aria-busy={loading}>
          <table>
            <thead>
              <tr>
                {columns.map(({ title, sort: key }) => (
                  <th scope="col" key={title} aria-sort={key && key === sort.key ? (sort.direction === "asc" ? "ascending" : "descending") : undefined}>
                    {key ? <button type="button" className="adminSort" onClick={() => changeSort(key)}>
                      {title}<span aria-hidden="true">{key === sort.key ? (sort.direction === "asc" ? "↑" : "↓") : "↕"}</span>
                    </button> : title}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data?.items.map((row) => (
                <tr key={row.id} onClick={() => open(row.id)}>
                  {columns.map(({ title, cell }, index) => (
                    <td key={title}>
                      {index === 0 ? <button type="button" className="adminRowLink" onClick={(event) => {
                        event.stopPropagation();
                        open(row.id);
                      }}>{cell(row)}</button> : cell(row)}
                    </td>
                  ))}
                </tr>
              ))}
              {!data?.items.length && <tr><td className="adminTableMessage" colSpan={columns.length}>
                {loading ? "Загружаем записи…" : "По этим условиям ничего не найдено"}
              </td></tr>}
            </tbody>
          </table>
        </div>
      )}
      <div className="adminPager">
        <span role="status">{total ? `${(currentPage - 1) * pageSize + 1}–${Math.min(currentPage * pageSize, total)} из ${total}` : "0 записей"}</span>
        <div>
          <label>На странице <Select value={size} onChange={(e) => { setSize(Number(e.target.value)); setPage(1); }}>
            {[10, 20, 50].map((value) => <option key={value}>{value}</option>)}
          </Select></label>
          <button type="button" aria-label="Предыдущая страница" disabled={loading || currentPage <= 1} onClick={() => setPage(currentPage - 1)}>←</button>
          <span aria-label="Текущая страница">{currentPage} / {pageCount}</span>
          <button type="button" aria-label="Следующая страница" disabled={loading || currentPage >= pageCount} onClick={() => setPage(currentPage + 1)}>→</button>
        </div>
      </div>
    </section>
  );
}

export function PrimaryCell({ title, subtitle }: { title: string; subtitle?: string }) {
  return <span><strong>{title}</strong>{subtitle && <small>{subtitle}</small>}</span>;
}
