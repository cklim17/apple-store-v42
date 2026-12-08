import { FormEvent, useEffect, useRef, useState } from "react";
import { api, commerce, date, DeliveryAddress, identity, labels, money, Order, PickupPoint } from "../api";
import { PickupDialog } from "../pickup";
import { Field, Icon, Select } from "../ui";
import { AccountDetail, Archived, EditorActions, EditorProps } from "./editors";
import { Page, Row } from "./table";

export type OrderDetail = Order & Row & { user_id: number; version: number };
type Choice = { id: number; name: string; email?: string | null; sku?: string; price?: number; available?: number };
type OrderLine = Choice & { quantity: number };

function Lookup({ title, placeholder, endpoint, pick }: {
  title: string; placeholder: string; endpoint: string; pick: (item: Choice) => void;
}) {
  const [query, setQuery] = useState("");
  const [choices, setChoices] = useState<Choice[]>([]);
  const [message, setMessage] = useState("");
  useEffect(() => {
    if (!query.trim()) {
      setChoices([]);
      setMessage("");
      return;
    }
    const controller = new AbortController();
    setChoices([]);
    setMessage("Ищем…");
    const id = window.setTimeout(async () => {
      try {
        const separator = endpoint.includes("?") ? "&" : "?";
        const data = await api<Page<Choice>>(endpoint + separator + new URLSearchParams({ q: query.trim(), size: "8" }),
          "GET", undefined, controller.signal);
        setChoices(data.items);
        setMessage(data.items.length ? "" : "Совпадений нет");
      } catch (e) {
        if (!controller.signal.aborted) setMessage((e as Error).message);
      }
    }, 240);
    return () => { window.clearTimeout(id); controller.abort(); };
  }, [endpoint, query]);

  return <div className="adminLookup">
    <Field type="search" label={title} placeholder={placeholder} value={query} onChange={(e) => setQuery(e.target.value)} />
    {message && <small role="status">{message}</small>}
    {choices.length > 0 && <ul aria-label="Результаты поиска">
      {choices.map((item) => <li key={item.id}>
        <button type="button" onClick={() => { pick(item); setQuery(""); }}>
          <span><strong>{item.name}</strong><small>{item.sku || item.email || "ID " + item.id}</small></span>
          {item.price != null && <span>{money(item.price)}<small>Доступно {item.available}</small></span>}
        </button>
      </li>)}
    </ul>}
  </div>;
}

function DeliveryFields({ initial, buyer }: { initial?: DeliveryAddress; buyer?: AccountDetail }) {
  const [point, setPoint] = useState<PickupPoint | undefined>(initial && "pickup_point" in initial ? initial.pickup_point : undefined);
  const [delivery, setDelivery] = useState(point ? "pickup" : "courier");
  const [mapCity, setMapCity] = useState("");
  const courier = initial && "city" in initial ? initial : undefined;
  const [city, setCity] = useState(courier?.city ?? point?.city ?? "Санкт-Петербург");
  return <fieldset>
    <legend>Доставка</legend>
    <div className="adminFormGrid">
      <Field label="Получатель" name="recipient" defaultValue={initial?.recipient ?? buyer?.name} maxLength={150} required />
      <Field label="Телефон получателя" name="phone" type="tel" defaultValue={initial?.phone} placeholder="+79991234567" pattern="\+[0-9]{8,15}" required />
      <label className="field">Способ получения
        <Select name="delivery" value={delivery} onChange={(e) => setDelivery(e.target.value)}>
          <option value="courier">Курьером</option>
          <option value="pickup">Пункт выдачи</option>
        </Select>
      </label>
      <Field label="Город" value={city} name="city" onChange={(e) => setCity(e.target.value)} maxLength={150} required />
    </div>
    {delivery === "courier" ? <div className="adminFormGrid">
      <Field label="Улица" name="street" defaultValue={courier?.street} maxLength={150} required />
      <Field label="Дом" name="house" defaultValue={courier?.house} maxLength={30} required />
      <Field label="Квартира или офис" name="apartment" defaultValue={courier?.apartment} maxLength={20} />
      <Field label="Почтовый индекс" name="postal" defaultValue={courier?.postal} pattern="[0-9]{6}" inputMode="numeric" />
    </div> : <div>
      {point && <p>{point.full_address}</p>}
      <input type="hidden" name="pickup" value={point ? JSON.stringify(point) : ""} />
      <button type="button" onClick={() => setMapCity(city.trim() || "Санкт-Петербург")}><Icon name="pin" size={17} /> {point ? "Изменить пункт выдачи" : "Выбрать пункт выдачи"}</button>
    </div>}
    {mapCity && <PickupDialog city={mapCity} onClose={() => setMapCity("")}
      onSelect={(next) => { setPoint(next); setCity(next.city); }} />}
  </fieldset>;
}

function addressFrom(form: FormData): DeliveryAddress {
  const read = (name: string) => String(form.get(name) ?? "").trim();
  const contact = { recipient: read("recipient"), phone: read("phone") };
  if (read("delivery") === "pickup") {
    const point = read("pickup");
    if (!point) throw new Error("Выберите пункт выдачи на карте");
    return { ...contact, pickup_point: JSON.parse(point) as PickupPoint };
  }
  return { ...contact, city: read("city"), street: read("street"), house: read("house"),
    apartment: read("apartment") || undefined, postal: read("postal") || undefined };
}

function OrderLines({ lines, setLines }: { lines: OrderLine[]; setLines: React.Dispatch<React.SetStateAction<OrderLine[]>> }) {
  return <fieldset>
    <legend>Товары</legend>
    {lines.map((item) => <div className="adminOrderLine" key={item.id}>
      <span><strong>{item.name}</strong><small>{item.sku ? item.sku + " · " : ""}{money(item.price ?? 0)}</small></span>
      <Field label={"Количество · " + item.name} type="number" min={1} max={item.available ?? 1000000} required value={item.quantity || ""}
        onChange={(e) => setLines((previous) => previous.map((line) => line.id === item.id ? { ...line, quantity: Number(e.target.value) } : line))} />
      <button type="button" aria-label={"Убрать " + item.name} onClick={() => setLines((previous) => previous.filter((line) => line.id !== item.id))}>
        <Icon name="x" size={16} />
      </button>
    </div>)}
    {lines.length < 50 && <Lookup title="Найти товар" placeholder="Название или артикул" endpoint={commerce + "/admin/products/table?status=available"}
      pick={(item) => setLines((previous) => previous.some((line) => line.id === item.id) ? previous : [...previous, { ...item, quantity: 1 }])} />}
    <div className="adminTotal"><span>Итого</span><strong>{money(lines.reduce((sum, item) => sum + (item.price ?? 0) * item.quantity, 0))}</strong></div>
  </fieldset>;
}

export function NewOrder({ run, saved }: EditorProps) {
  const [buyer, setBuyer] = useState<AccountDetail>();
  const [lines, setLines] = useState<OrderLine[]>([]);
  const retry = useRef<{ key: string; form: string } | undefined>(undefined);
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    run(async () => {
      if (!buyer || !lines.length) throw new Error("Выберите покупателя и добавьте товары");
      const data = { user_id: buyer.id, address: addressFrom(form),
        items: Object.fromEntries(lines.map(({ id, quantity }) => [id, quantity])),
      };
      const serialized = JSON.stringify(data);
      if (retry.current?.form !== serialized) {
        retry.current = { form: serialized, key: crypto.randomUUID() };
      }
      const order = await api<{ id: number }>(commerce + "/admin/orders", "POST", { ...data, key: retry.current.key });
      saved("Создан заказ № " + order.id);
    });
  }

  return <form className="adminForm" onSubmit={submit}>
    <fieldset>
      <legend>Покупатель</legend>
      {buyer ? <div className="adminSelected"><span><strong>{buyer.name}</strong><small>{buyer.email || "ID " + buyer.id}</small></span>
        <button type="button" onClick={() => setBuyer(undefined)}>Изменить</button>
      </div> : <Lookup title="Найти покупателя" placeholder="Имя, почта или ID" endpoint={identity + "/admin/users"}
        pick={(entry) => run(async () => setBuyer(await api<AccountDetail>(identity + "/admin/users/" + entry.id)))} />}
    </fieldset>
    <OrderLines lines={lines} setLines={setLines} />
    <DeliveryFields key={buyer?.id ?? 0} buyer={buyer} />
    <p className="adminHint">Заказ появится в аккаунте покупателя с ожиданием оплаты. Наличие и итоговую стоимость проверит сервер.</p>
    <EditorActions save="Создать заказ" />
  </form>;
}

export function OrderEditor({ item, run, saved }: EditorProps & { item: OrderDetail }) {
  const { address } = item;
  const [lines, setLines] = useState<OrderLine[]>(item.items);
  const archived = Boolean(item.archived_at);
  const canEdit = !archived && ["awaiting", "paid", "processing"].includes(item.state) && !item.shipment.requested;
  const canEditLines = canEdit && item.state === "awaiting" && !Object.keys(item.attempts).length && Date.parse(item.deadline) > Date.now();
  const canDelete = !archived && ["awaiting", "paid", "cancelled", "completed"].includes(item.state);
  const fulfil = (action: "process" | "ship") => run(async () => {
    await api(commerce + "/orders/" + item.id + "/fulfillment/transitions", "POST", { action, key: crypto.randomUUID() });
    saved(action === "process" ? "Заказ принят в обработку" : "Заявка на доставку отправлена", false);
  });

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canEdit) return;
    const form = new FormData(e.currentTarget);
    run(async () => {
      if (canEditLines && !lines.length) throw new Error("В заказе должен остаться хотя бы один товар");
      await api(commerce + "/admin/orders/" + item.id, "PUT", {
        version: item.version, address: addressFrom(form),
        items: canEditLines ? Object.fromEntries(lines.map(({ id, quantity }) => [id, quantity])) : undefined,
      });
      saved("Заказ обновлён");
    });
  }

  const remove = canDelete ? () => run(async () => {
    await api(commerce + "/admin/orders/" + item.id + "?version=" + item.version, "DELETE");
    saved("Заказ перемещён в архив");
  }) : undefined;
  const explanation = item.state === "completed" ? "Выполненный заказ останется в истории покупателя." : item.state === "paid"
    ? "Заказ будет отменён, резерв освобождён, а оплата отправлена на возврат."
    : "Отменённый заказ сохранится в архиве. Если оплата ещё ожидалась, резерв будет освобождён.";
  return <form className="adminForm" onSubmit={submit}>
    {archived && <Archived />}
    <dl className="adminFacts">
      <div><dt>Статус</dt><dd>{labels[item.state] || item.state}</dd></div>
      <div><dt>Создан</dt><dd>{date(item.created_at)}</dd></div>
      <div><dt>Покупатель</dt><dd>ID {item.user_id}</dd></div>
      <div><dt>Итого</dt><dd>{money(item.total)}</dd></div>
    </dl>
    {canEditLines ? <OrderLines lines={lines} setLines={setLines} /> : <fieldset>
      <legend>Состав заказа</legend>
      <ul className="adminOrderItems">{item.items.map((line) => <li key={line.id}>
        <span>{line.name} <small>× {line.quantity}</small></span><strong>{money(line.price * line.quantity)}</strong>
      </li>)}</ul>
    </fieldset>}
    {canEdit ? <DeliveryFields key={item.version} initial={address} /> : <fieldset>
      <legend>Доставка</legend>
      <p>{address.recipient} · {address.phone}</p>
      <p>{"pickup_point" in address ? address.pickup_point.full_address : [address.city, address.street, address.house, address.apartment].filter(Boolean).join(", ")}</p>
      <small>{labels[item.shipment.status] || item.shipment.status}</small>
    </fieldset>}
    {Object.values(item.attempts).length > 0 && <fieldset>
      <legend>Оплата и возвраты</legend>
      <ul className="adminOrderItems">{Object.values(item.attempts).map((attempt) => <li key={attempt.id}>
        <span>Платёж {attempt.payment_id ?? "—"} · {labels[attempt.status] || attempt.status}
          {attempt.refund !== "none" && <small> · {labels[attempt.refund] || attempt.refund}</small>}
        </span>
        {attempt.refund === "failed" && <button type="button" onClick={() => run(async () => {
          await api("/api/payments/v1/refunds/" + attempt.id + "/retries", "POST");
          saved("Возврат отправлен на повтор", false);
        })}>Повторить возврат</button>}
      </li>)}</ul>
    </fieldset>}
    {!archived && item.state === "paid" && <button type="button" className="secondary" onClick={() => fulfil("process")}>Принять в обработку</button>}
    {!archived && item.state === "processing" && !item.shipment.requested &&
      <button type="button" className="secondary" onClick={() => fulfil("ship")}>Передать в доставку</button>}
    {(canEdit || canDelete) && <EditorActions save={canEdit ? "Сохранить заказ" : ""}
      remove={remove} explanation={explanation} />}
  </form>;
}
