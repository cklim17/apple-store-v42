import { useEffect, useRef, useState } from "react";
import { api, can, Category, commerce, date, identity, labels, money, User } from "./api";
import { useToast } from "./toast";
import { Icon, Run } from "./ui";
import { AdminTable, PrimaryCell } from "./admin/table";
import { AccountDetail, CategoryDetail, CategoryEditor, Dialog, ProductDetail, ProductEditor, UserEditor } from "./admin/editors";
import { NewOrder, OrderDetail, OrderEditor } from "./admin/orders";
import "./admin/style.css";

type Tab = "products" | "categories" | "orders" | "users";
type Entry = ProductDetail | CategoryDetail | OrderDetail | AccountDetail;
type Selection = { tab: Tab; id?: number };

const tabs = [
  { id: "products", name: "Товары", permission: "catalog.manage", create: "Добавить товар" },
  { id: "categories", name: "Категории", permission: "catalog.manage", create: "Добавить категорию" },
  { id: "orders", name: "Заказы", permission: "orders.read_all", create: "Добавить заказ" },
  { id: "users", name: "Пользователи", permission: "users.manage" },
] as const;
const orderStates = ["awaiting", "paid", "processing", "shipped", "completed", "cancelled"];
const buyerRole = (role: string) => role === "admin" ? "Администратор" : "Покупатель";
const adminPath = (tab: Tab) => (tab === "users" ? identity : commerce) + "/admin/" + tab;
type ProductRow = ProductDetail & { category_name: string };
type OrderRow = OrderDetail & { recipient: string; delivery: "pickup" | "courier" };

function Status({ archived, name, tone }: { archived: string | null; name: string; tone?: string }) {
  return <span className="adminStatus" data-tone={archived ? undefined : tone}>{archived ? "В архиве" : name}</span>;
}

export function AdminPanel({ categories, refresh, run, user, busy }: {
  categories: Category[];
  refresh: () => Promise<void>;
  run: Run;
  user: User;
  busy: boolean;
}) {
  const notify = useToast();
  const allowed = tabs.filter(({ permission }) => can(user, permission));
  const [active, setActive] = useState<Tab>(allowed[0]?.id ?? "products");
  const [selection, select] = useState<Selection>();
  const [record, setRecord] = useState<Entry>();
  const [revision, setRevision] = useState(0);
  const [loadError, setLoadError] = useState("");
  const createMenu = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    if (!selection?.id) return;
    const controller = new AbortController();
    setLoadError("");
    api<Entry>(adminPath(selection.tab) + "/" + selection.id, "GET", undefined, controller.signal)
      .then(setRecord)
      .catch((e) => { if (!controller.signal.aborted) setLoadError(e.message); });
    return () => controller.abort();
  }, [selection, revision]);

  function open(next: Selection) {
    setRecord(undefined);
    setLoadError("");
    select(next);
  }
  function saved(message: string, close = true) {
    if (selection?.tab === "categories") void refresh().catch((e) => notify(e.message));
    if (close) select(undefined);
    setRevision((value) => value + 1);
    notify(message, "success");
  }

  const current = allowed.find(({ id }) => id === active) ?? allowed[0];
  const props = { revision, open: (id: number) => open({ tab: active, id }) };
  const editor = { run, saved };
  const addable = allowed.filter((section) => "create" in section && (section.id !== "orders" || can(user, "orders.manage")));
  const label = selection
    ? tabs.find((entry) => entry.id === selection.tab)
    : undefined;
  const title = selection?.id
    ? selection.tab === "orders" ? "Заказ № " + selection.id
      : record && "name" in record ? record.name : "Карточка записи"
    : label && "create" in label ? label.create : "Карточка записи";

  function table() {
    switch (current?.id) {
      case "products":
        return <AdminTable<ProductRow> key="products" endpoint={adminPath("products") + "/table"}
          placeholder="Название или артикул" {...props}
          filters={[
            { key: "category", title: "Категория", options: [["", "Все категории"], ...categories.map(({ id, name }): [string, string] => [String(id), name])] },
            { key: "status", title: "Статус", options: [["", "Любой"], ["visible", "В каталоге"], ["hidden", "Скрыт"], ["available", "В наличии"]] },
          ]}
          columns={[
            { title: "Товар", sort: "name", cell: (p) => <PrimaryCell title={p.name} subtitle={p.sku} /> },
            { title: "Категория", sort: "category", cell: (p) => p.category_name },
            { title: "Цена", sort: "price", cell: (p) => money(p.price) },
            { title: "Доступно", sort: "available", cell: (p) => p.available + " шт." },
            { title: "Статус", sort: "active", cell: (p) => <Status archived={p.archived_at} name={p.active ? "В каталоге" : "Скрыт"} tone={p.active ? "green" : undefined} /> },
          ]}
        />;
      case "categories":
        return <AdminTable<CategoryDetail> key="categories" endpoint={adminPath("categories") + "/table"}
          placeholder="Название категории" {...props}
          filters={[{ key: "stock", title: "Наполнение", options: [["", "Любое"], ["populated", "С товарами"], ["empty", "Пустые"]] }]}
          columns={[
            { title: "Категория", sort: "name", cell: (c) => <PrimaryCell title={c.name} subtitle={"ID " + c.id} /> },
            { title: "Товаров", sort: "products", cell: (c) => c.products },
            { title: "Статус", cell: (c) => <Status archived={c.archived_at} name="Действует" tone="green" /> },
          ]}
        />;
      case "orders":
        return <AdminTable<OrderRow> key="orders" endpoint={adminPath("orders") + "/table"}
          placeholder="Номер, получатель или телефон" {...props}
          filters={[
            { key: "status", title: "Статус", options: [["", "Любой"], ...orderStates.map((state): [string, string] => [state, labels[state]])] },
            { key: "delivery", title: "Доставка", options: [["", "Любая"], ["courier", "Курьером"], ["pickup", "Пункт выдачи"]] },
          ]}
          columns={[
            { title: "Заказ", sort: "id", cell: (order) => <PrimaryCell title={"№ " + order.id} subtitle={order.delivery === "pickup" ? "Пункт выдачи" : "Курьером"} /> },
            { title: "Получатель", sort: "recipient", cell: (order) => order.recipient },
            { title: "Дата", sort: "created", cell: (order) => date(order.created_at) },
            { title: "Сумма", sort: "total", cell: (order) => money(order.total) },
            { title: "Статус", sort: "state", cell: (order) => <Status archived={order.archived_at} name={labels[order.state]}
              tone={order.state === "completed" ? "green" : order.state === "cancelled" ? undefined : "blue"} /> },
          ]}
        />;
      case "users":
        return <AdminTable<AccountDetail> key="users" endpoint={adminPath("users")}
          placeholder="Имя, почта или ID" {...props}
          filters={[{ key: "role", title: "Роль", options: [["", "Любая"], ["customer", "Покупатель"], ["admin", "Администратор"]] }]}
          columns={[
            { title: "Пользователь", sort: "name", cell: (u) => <PrimaryCell title={u.name} subtitle={"ID " + u.id} /> },
            { title: "Почта", sort: "email", cell: (u) => u.email || "—" },
            { title: "Роль", sort: "role", cell: (u) => buyerRole(u.role) },
            { title: "Создан", sort: "created", cell: (u) => u.created_at ? date(u.created_at) : "—" },
            { title: "Статус", cell: (u) => <Status archived={u.archived_at} name="Активен" tone="green" /> },
          ]}
        />;
    }
  }

  function card() {
    if (!selection) return null;
    if (selection.id && !record) {
      return loadError ? <div className="adminTableMessage" role="status">
        <p>{loadError}</p><button onClick={() => setRevision((value) => value + 1)}>Повторить</button>
      </div> : <p role="status">Загружаем карточку…</p>;
    }
    switch (selection.tab) {
      case "products": return <ProductEditor item={record as ProductDetail | undefined} categories={categories} {...editor} />;
      case "categories": return <CategoryEditor item={record as CategoryDetail | undefined} {...editor} />;
      case "orders": return record ? <OrderEditor item={record as OrderDetail} {...editor} /> : <NewOrder {...editor} />;
      case "users": return record && <UserEditor item={record as AccountDetail} actor={user} {...editor} />;
    }
  }

  return <section className="adminPage" aria-label="Управление магазином">
    <div className="adminHeading">
      <h1>Управление магазином</h1>
      {addable.length > 0 && <details className="adminCreate" ref={createMenu}>
        <summary className="primary"><Icon name="plus" size={18} /> Добавить <Icon name="chevron" size={15} /></summary>
        <div>
          {addable.map((section) => <button key={section.id} type="button" onClick={() => {
            if (createMenu.current) createMenu.current.open = false;
            setActive(section.id);
            open({ tab: section.id });
          }}>{ "create" in section ? section.create : section.name }</button>)}
        </div>
      </details>}
    </div>
    <div className="adminTabs" aria-label="Разделы управления">
      {allowed.map(({ id, name }) => <button key={id} type="button" aria-pressed={id === current?.id} onClick={() => setActive(id)}>{name}</button>)}
    </div>
    {table()}
    {selection && <Dialog title={title} close={() => select(undefined)} busy={busy}>
      <fieldset className="adminEditorShell" disabled={busy}>{card()}</fieldset>
    </Dialog>}
  </section>;
}
