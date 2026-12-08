import { FormEvent, useEffect, useRef, useState } from "react";
import {
  api,
  commerce,
  money,
  go,
  date,
  labels,
  Cart,
  Order,
  User,
  ApiError,
  PickupPoint,
} from "./api";
import { PickupDialog } from "./pickup";
import { Empty, EmptyShopPage, Field, Icon, Picture, Run, useFormErrors } from "./ui";
import { useToast } from "./toast";

async function openPayment(orderId: number) {
  const page = location.href;
  const path = commerce + "/orders/" + orderId;
  const { attempt_id } = await api<{ attempt_id: string }>(path + "/pay", "POST", {
    key: crypto.randomUUID(),
  });
  const stopAt = performance.now() + 15_000;
  while (location.href === page && performance.now() < stopAt) {
    const order = await api<Order>(path);
    const attempt = order.attempts[attempt_id];
    if (
      location.href !== page ||
      order.state !== "awaiting" ||
      Date.parse(order.deadline) <= Date.now() ||
      attempt?.status !== "pending"
    )
      return;
    if (attempt.url) {
      if (!attempt.url.startsWith("/bank/")) location.assign(attempt.url);
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 600));
  }
}

export function Basket({
  cart,
  update,
  changeQuantity,
  run,
  user,
  signIn,
}: {
  cart: Cart;
  update: (c: Cart) => void;
  changeQuantity: (id: number, quantity: number) => Promise<void>;
  run: Run;
  user: User | null;
  signIn: () => void;
}) {
  const notify = useToast();
  const retry = useRef<{ body: string; key: string } | null>(null);
  const feedback = useFormErrors();
  const [method, setMethod] = useState<"courier" | "pickup">("courier");
  const [point, setPoint] = useState<PickupPoint>();
  const [mapCity, setMapCity] = useState<string>();
  const city = useRef("");
  const unavailable = cart.items.some(
    (line) => line.active === false || (line.available !== undefined && line.quantity > line.available),
  );
  function checkout(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    feedback.clear();
    const data = new FormData(e.currentTarget);
    data.delete("deliveryMethod");
    const form = Object.fromEntries(data);
    if (method === "pickup" && !point) return;
    const address =
      method === "pickup"
        ? { recipient: form.recipient, phone: form.phone, pickup_point: point }
        : Object.fromEntries(Object.entries(form).filter(([, v]) => v !== ""));
    const payload = {
      version: cart.version,
      prices: Object.fromEntries(cart.items.map((l) => [l.id, l.price])),
      address,
    };
    const body = JSON.stringify(payload);
    if (retry.current?.body !== body)
      retry.current = { body, key: crypto.randomUUID() };
    const key = retry.current.key;
    run(async () => {
      let id: number;
      try {
        ({ id } = await api<{ id: number }>(commerce + "/orders", "POST", {
          ...payload,
          key,
        }));
      } catch (e) {
        if (feedback.apply(e, Object.keys(form))) {
          notify("Проверьте данные для доставки.");
          return;
        }
        if (e instanceof ApiError && e.status === 409)
          update(await api<Cart>(commerce + "/cart"));
        throw e;
      }
      go("orders");
      await Promise.all([
        api<Cart>(commerce + "/cart").then(update),
        openPayment(id),
      ]);
    });
  }
  return (
    <>
      <div className="basketHeading">
        <h1>Корзина</h1>
        {cart.items.length > 0 && <strong>{money(cart.total)}</strong>}
      </div>
      {!cart.items.length ? (
        <EmptyShopPage icon="bag" title="Корзина пуста" />
      ) : (
        <div className="split basket">
          <div className="panel basketItems">
            {cart.items.map((l) => (
              <div className="line" key={l.id}>
                <div className="thumb">
                  <Picture src={l.image} name={l.name} />
                </div>
                <div>
                  <b>{l.name}</b>
                  <small className={l.active === false || l.available === 0 ? "lineUnavailable" : undefined}>
                    {money(l.price)} · {l.active === false || l.available === 0
                      ? "Нет в наличии"
                      : `доступно ${l.available} шт.`}
                  </small>
                  <div className="step">
                    <button
                      aria-label="Уменьшить"
                      disabled={l.quantity > 1 && (l.active === false || l.available === 0)}
                      onClick={() => run(() => changeQuantity(
                        l.id,
                        Math.min(l.quantity - 1, l.available ?? l.quantity - 1),
                      ))}
                    >
                      −
                    </button>
                    {l.quantity}
                    <button
                      aria-label="Увеличить"
                      disabled={l.active === false || (l.available !== undefined && l.quantity >= l.available)}
                      onClick={() => run(() => changeQuantity(l.id, l.quantity + 1))}
                    >
                      +
                    </button>
                  </div>
                </div>
                <div className="right">
                  <b>{money(l.quantity * l.price)}</b>
                  <button
                    className="textBtn"
                    onClick={() => run(() => changeQuantity(l.id, 0))}
                  >
                    Удалить
                  </button>
                </div>
              </div>
            ))}
          </div>
          {user ? <form
            className="panel checkoutPanel"
            onSubmit={checkout}
            onInvalid={feedback.onInvalid}
            onInput={feedback.onInput}
          >
            <h2>Доставка и оплата</h2>
            <fieldset className="deliveryMethod">
              <legend>Способ получения</legend>
              <div className="deliveryOptions">
                <label>
                  <input
                    type="radio"
                    name="deliveryMethod"
                    checked={method === "courier"}
                    onChange={() => {
                      feedback.clear();
                      setMethod("courier");
                    }}
                  />
                  Курьер
                </label>
                <label>
                  <input
                    type="radio"
                    name="deliveryMethod"
                    checked={method === "pickup"}
                    onChange={() => {
                      feedback.clear();
                      setMethod("pickup");
                    }}
                  />
                  Пункт выдачи
                </label>
              </div>
            </fieldset>
            {method === "pickup" && (
              <div className="pickupChoice">
                {point && <p>{point.full_address}</p>}
                <button
                  type="button"
                  onClick={() =>
                    setMapCity(point?.city || city.current || "Санкт-Петербург")
                  }
                >
                  {point ? "Изменить пункт выдачи" : "Выбрать на карте"}
                </button>
              </div>
            )}
            <fieldset
              className="courierAddress"
              disabled={method === "pickup"}
              hidden={method === "pickup"}
            >
              <div className="two">
                <Field
                  label="Город"
                  name="city"
                  error={feedback.errors.city}
                  onChange={(event) => {
                    city.current = event.currentTarget.value.trim();
                  }}
                  required
                  maxLength={150}
                />
                <Field
                  label="Улица"
                  name="street"
                  error={feedback.errors.street}
                  required
                  maxLength={150}
                />
                <Field
                  label="Дом"
                  name="house"
                  error={feedback.errors.house}
                  required
                  maxLength={30}
                />
                <Field
                  label="Квартира"
                  name="apartment"
                  error={feedback.errors.apartment}
                  maxLength={20}
                />
              </div>
              <Field
                label="Индекс (необязательно)"
                name="postal"
                error={feedback.errors.postal}
                pattern="[0-9]{6}"
              />
            </fieldset>
            <fieldset className="checkoutContact">
              <legend>Контактные данные</legend>
              <div className="two">
                <Field
                  label="Получатель"
                  name="recipient"
                  error={feedback.errors.recipient}
                  defaultValue={user.name}
                  autoComplete="name"
                  required
                  maxLength={150}
                />
                <Field
                  label="Телефон"
                  name="phone"
                  error={feedback.errors.phone}
                  type="tel"
                  autoComplete="tel"
                  pattern={"\\+[0-9]{8,15}"}
                  placeholder="+79991234567"
                  required
                />
              </div>
            </fieldset>
            <div className="checkoutTotal">
              <div>
                <span>Доставка</span>
                <strong>{money(0)}</strong>
              </div>
              <div>
                <b>К оплате</b>
                <strong>{money(cart.total)}</strong>
              </div>
            </div>
            {unavailable && <p className="lineUnavailable">Уточните количество товаров или удалите недоступные позиции.</p>}
            <button className="primary" disabled={unavailable || (method === "pickup" && !point)}>
              Подтвердить заказ и оплатить
            </button>
          </form> : (
            <section className="panel checkoutPanel">
              <h2>Оформление заказа</h2>
              <div className="checkoutTotal">
                <div>
                  <b>Итого</b>
                  <strong>{money(cart.total)}</strong>
                </div>
              </div>
              <button className="primary" onClick={signIn}>Войти для оформления</button>
            </section>
          )}
        </div>
      )}
      {mapCity && (
        <PickupDialog
          city={mapCity}
          onClose={() => setMapCity(undefined)}
          onSelect={setPoint}
        />
      )}
    </>
  );
}

export function Orders({ staff = false, run }: { staff?: boolean; run: Run }) {
  const notify = useToast();
  const [orders, set] = useState<Order[]>([]),
    [loaded, load] = useState(false),
    [failed, setFailed] = useState(false);
  const url = commerce + (staff ? "/admin/orders" : "/orders");
  async function reload() {
    set(await api<Order[]>(url));
    load(true);
    setFailed(false);
  }
  useEffect(() => {
    let live = true;
    let lastError = "";
    async function refresh() {
      try {
        const data = await api<Order[]>(url);
        if (live) {
          set(data);
          load(true);
          setFailed(false);
          lastError = "";
        }
      } catch (e) {
        const message = (e as Error).message;
        if (live) {
          setFailed(true);
          if (message !== lastError) notify(message);
          lastError = message;
        }
      }
    }
    refresh();
    const id = setInterval(refresh, 2000);
    return () => {
      live = false;
      clearInterval(id);
    };
  }, [url, notify]);
  function cmd(id: number, action: string) {
    run(async () => {
      const resource = action === "pay" ? "payments"
        : action === "cancel" ? "cancellations" : "fulfillment/transitions";
      await api(commerce + "/orders/" + id + "/" + resource, "POST", {
        key: crypto.randomUUID(),
        ...(resource === "fulfillment/transitions" && { action }),
      });
      await reload();
    });
  }
  const Heading = staff ? "h2" : "h1";
  let emptyOrders;
  if (failed) {
    emptyOrders = <Empty><button onClick={() => run(reload)}>Повторить загрузку</button></Empty>;
  } else if (!loaded) {
    emptyOrders = <Empty>Загружаем заказы…</Empty>;
  } else if (staff) {
    emptyOrders = <Empty>Заказов пока нет</Empty>;
  } else {
    emptyOrders = <EmptyShopPage icon="orders" title="Заказов пока нет" />;
  }
  return (
    <section className="ordersSection" aria-labelledby="orders-heading">
      <Heading id="orders-heading" className="pageHeading">
        {staff ? "Заказы покупателей" : "Мои заказы"}
      </Heading>
      {!orders.length && emptyOrders}
      <div className="ordersList">
        {orders.map((order) => (
          <OrderCard
            key={order.id}
            order={order}
            staff={staff}
            action={(name) => cmd(order.id, name)}
            pay={() => run(() => openPayment(order.id))}
            retryRefund={(attempt) =>
              run(async () => {
                await api(
                  "/api/payments/v1/refunds/" + attempt + "/retries",
                  "POST",
                );
                await reload();
              })
            }
          />
        ))}
      </div>
    </section>
  );
}

function OrderCard({
  order,
  staff,
  action,
  pay,
  retryRefund,
}: {
  order: Order;
  staff: boolean;
  action: (name: string) => void;
  pay: () => void;
  retryRefund: (attempt: string) => void;
}) {
  const attempts = Object.values(order.attempts);
  const pending = attempts.find((attempt) => attempt.status === "pending");
  const payable =
    order.state === "awaiting" && Date.parse(order.deadline) > Date.now();
  const canCancel = !staff && ["awaiting", "paid"].includes(order.state);
  const canProcess = staff && order.state === "paid";
  const canShip =
    staff && order.state === "processing" && !order.shipment.requested;
  const { address } = order;
  const pickup = "pickup_point" in address;
  const location = pickup
    ? address.pickup_point.full_address
    : [address.city, address.street, address.house, address.apartment, address.postal]
        .filter(Boolean)
        .join(", ");
  return (
    <article className="order" aria-labelledby={"order-title-" + order.id}>
      <div className="orderHead">
        <div className="orderIdentity">
          <span className="orderIcon">
            <Icon name="bag" size={19} />
          </span>
          <div>
            <h2 id={"order-title-" + order.id}>Заказ № {order.id}</h2>
            <time dateTime={order.created_at}>{date(order.created_at)}</time>
          </div>
        </div>
        <span className="orderStatus" data-state={order.state}>
          {labels[order.state]}
        </span>
      </div>

      <ul className="orderItems">
        {order.items.map((item) => (
          <li className="orderLine" key={item.id}>
            <div className="orderProduct">
              {item.image && (
                <div className="thumb">
                  <Picture src={item.image} name={item.name} loading="lazy" />
                </div>
              )}
              <div>
                <strong>{item.name}</strong>
                <small>{item.quantity} шт.</small>
              </div>
            </div>
            <strong className="orderPrice">
              {money(item.price * item.quantity)}
            </strong>
          </li>
        ))}
      </ul>

      <div className="orderDelivery">
        <Icon name="pin" size={19} />
        <div>
          <strong>{pickup ? "Пункт выдачи" : "Курьерская доставка"}</strong>
          <p>{location}</p>
          {order.shipment.status !== "new" && (
            <small>{labels[order.shipment.status]}</small>
          )}
        </div>
      </div>

      <div className="orderFooter">
        <div className="orderTotal">
          <span>Итого</span>
          <strong>{money(order.total)}</strong>
          {payable && <small>Оплатить до {date(order.deadline)}</small>}
        </div>
        {((!staff && payable) || canCancel || canProcess || canShip) && (
          <div className="actions orderActions">
            {!staff && payable && (pending?.url ? (
              <a className="primary" href={pending.url} rel="noreferrer">
                {pending.url.startsWith("/bank/")
                  ? "Открыть учебную кассу"
                  : "Оплатить через Т‑Банк (демо)"}
              </a>
            ) : (
              <button className="primary" disabled={!!pending} onClick={pay}>
                {pending ? "Подключаем кассу…" : "Перейти к оплате"}
              </button>
            ))}
            {canProcess && (
              <button className="primary" onClick={() => action("process")}>
                Начать обработку
              </button>
            )}
            {canShip && (
              <button className="primary" onClick={() => action("ship")}>
                Передать заявку в доставку
              </button>
            )}
            {canCancel && (
              <button className="textBtn orderCancel" onClick={() => action("cancel")}>
                Отменить заказ
              </button>
            )}
          </div>
        )}
      </div>

      <details className="orderDetails">
        <summary>
          Детали заказа
          <Icon name="chevron" size={16} />
        </summary>
        <dl>
          <div>
            <dt>Получатель</dt>
            <dd>
              {address.recipient}
              <span>{address.phone}</span>
            </dd>
          </div>
          <div>
            <dt>Статус доставки</dt>
            <dd>{labels[order.shipment.status]}</dd>
          </div>
          {attempts.map((attempt, index) => (
            <div key={attempt.id}>
              <dt>Оплата № {attempt.payment_id ?? index + 1}</dt>
              <dd>
                {labels[attempt.status]}
                {attempt.refund !== "none" && <span>{labels[attempt.refund]}</span>}
                {staff && attempt.refund === "failed" && (
                  <button className="textBtn" onClick={() => retryRefund(attempt.id)}>
                    Повторить возврат
                  </button>
                )}
              </dd>
            </div>
          ))}
        </dl>
      </details>
    </article>
  );
}
