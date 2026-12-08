import { Cart, Line } from "./api";

export const guestCartStorage = "forma.guest-cart.v1";
const maxLines = 100;
const maxQuantity = 1_000_000;

export type GuestCart = {
  key: string;
  items: Line[];
};

export function readGuestCart(): GuestCart | null {
  try {
    const saved = JSON.parse(localStorage.getItem(guestCartStorage) ?? "null");
    if (
      typeof saved?.key === "string" &&
      /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(saved.key) &&
      Array.isArray(saved.items) &&
      saved.items.length > 0 &&
      saved.items.length <= maxLines &&
      saved.items.every(
        (line: Line) =>
          Number.isSafeInteger(line?.id) &&
          line.id > 0 &&
          typeof line.name === "string" &&
          Number.isSafeInteger(line.price) &&
          line.price > 0 &&
          Number.isInteger(line.quantity) &&
          line.quantity >= 1 &&
          line.quantity <= maxQuantity,
      )
    ) return saved;
  } catch {
    return null;
  }
  return null;
}

export function writeGuestCart(items: Line[]): GuestCart | null {
  if (items.length > maxLines) throw new Error("В корзине уже 100 разных товаров");
  if (items.some((line) => line.quantity > Math.min(line.available ?? maxQuantity, maxQuantity)))
    throw new Error("Недостаточно товара в наличии");
  const cart = items.length ? { key: crypto.randomUUID(), items } : null;
  if (cart) localStorage.setItem(guestCartStorage, JSON.stringify(cart));
  else localStorage.removeItem(guestCartStorage);
  return cart;
}

export function guestCartView(saved: GuestCart | null): Cart {
  const items = saved?.items ?? [];
  return {
    version: 1,
    items,
    total: items.reduce((sum, line) => sum + line.quantity * line.price, 0),
  };
}
