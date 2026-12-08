export const commerce = "/api/commerce/v1";
export const identity = "/api/identity/v1";
export type User = { id: number; role: "admin" | "customer"; name: string; permissions: string[] };
export function can(user: User | null, permission: string) {
  return user?.permissions?.includes(permission) ?? false;
}
export type Category = { id: number; name: string; version: number };
export type Product = {
  id: number;
  sku: string;
  category_id: number;
  name: string;
  description: string;
  image: string;
  specs: Record<string, string>;
  price: number;
  available: number;
  stock: number;
  reserved: number;
  active: boolean;
  version: number;
};
export type Line = {
  id: number;
  name: string;
  quantity: number;
  price: number;
  image?: string;
  available?: number;
  active?: boolean;
};
export type Cart = { version: number; total: number; items: Line[] };
export type Attempt = {
  id: string;
  payment_id?: number;
  status: string;
  refund: string;
  url: string | null;
};
export type PickupPoint = { id: string; city: string; full_address: string };
type Recipient = { recipient: string; phone: string };
export type DeliveryAddress = Recipient & (
  | { city: string; street: string; house: string; apartment?: string; postal?: string }
  | { pickup_point: PickupPoint }
);
export type Order = {
  id: number;
  state: string;
  total: number;
  created_at: string;
  deadline: string;
  items: Line[];
  address: DeliveryAddress;
  shipment: { status: string; requested: boolean; delivery_id?: number };
  attempts: Record<string, Attempt>;
};
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public fields: Record<string, string> = {},
  ) {
    super(message);
  }
}
export async function api<T>(
  url: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const file = body instanceof Blob;
  const response = await fetch(url, {
    method,
    signal,
    headers: {
      "Content-Type": file ? body.type || "application/octet-stream" : "application/json",
      "X-Store-Request": "1",
    },
    body: file ? body : body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const fields: Record<string, string> = {};
    if (Array.isArray(error.detail)) {
      for (const issue of error.detail) {
        if (issue.loc?.[0] === "body" && issue.loc.length > 1)
          fields[issue.loc.slice(1).join(".")] = issue.msg;
      }
    }
    const detail = Array.isArray(error.detail)
      ? error.detail
          .map(
            (e: { loc: string[]; msg: string }) =>
              e.loc.slice(1).join(".") + " — " + e.msg,
          )
          .join(". ")
      : error.detail;
    throw new ApiError(
      response.status,
      detail ||
        (
          { 401: "Войдите в аккаунт", 403: "Доступ запрещён" } as Record<
            number,
            string
          >
        )[response.status] ||
        "Сервис временно недоступен",
      fields,
    );
  }
  return response.json();
}
const currency = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "RUB",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});
const orderDate = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
export const money = (kop: number) => currency.format(kop / 100);
export const date = (iso: string) => orderDate.format(new Date(iso));
export const go = (route: string) => {
  location.hash = route;
};
export const labels: Record<string, string> = {
  awaiting: "Ожидает оплаты",
  paid: "Оплачен",
  processing: "В обработке",
  shipped: "Передан в доставку",
  completed: "Выполнен",
  cancelled: "Отменён",
  pending: "Ожидается подтверждение",
  succeeded: "Успешна",
  declined: "Отклонена",
  requested: "Возврат запрошен",
  refunded: "Возвращена",
  failed: "Ошибка возврата",
  new: "Не передана",
  accepted: "Заявка принята",
  handed: "Передано перевозчику",
  transit: "В пути",
  delivered: "Доставлено",
};
