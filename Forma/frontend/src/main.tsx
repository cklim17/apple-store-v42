import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createRoot } from "react-dom/client";
import {
  api,
  can,
  commerce,
  identity,
  Cart,
  Category,
  User,
  Product,
  ApiError,
  go,
} from "./api";
import { Catalog, Detail } from "./catalog";
import { Basket, Orders } from "./buy";
import { Login, MagicConfirm } from "./auth";
import { AdminPanel } from "./admin";
import { Landing } from "./landing";
import { ToastProvider, useToast } from "./toast";
import { Empty, Icon } from "./ui";
import {
  guestCartStorage,
  guestCartView,
  readGuestCart,
  writeGuestCart,
} from "./guest-cart";
import "./style.css";

const emptyCart: Cart = { items: [], version: 1, total: 0 };
const mobileLayout = "(max-width: 580px)";
function routeName() {
  return location.hash.slice(1) || "home";
}
function Shop() {
  const notify = useToast();
  const [route, setRoute] = useState(routeName()),
    [user, setUser] = useState<User | null>(null),
    [ready, setReady] = useState(false),
    [cart, setCart] = useState<Cart>(emptyCart),
    [guestCart, setGuestCart] = useState(readGuestCart),
    [cartLoadFailed, setCartLoadFailed] = useState(false),
    [cartRetry, setCartRetry] = useState(0),
    [categories, setCategories] = useState<Category[]>([]),
    [added, setAdded] = useState<{ id: number; name: string } | null>(null),
    [busy, setBusy] = useState(false);
  const lock = useRef(false),
    afterLogin = useRef("orders");
  const lastProducts = useRef<Product[]>([]);
  const cartUser = useRef<number | null>(null);
  const catalogScroll = useRef(0);
  const catalogHref = useRef("#catalog");
  const accountMenu = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLElement>(null);
  const remember = useCallback((items: Product[]) => {
    lastProducts.current = items;
  }, []);
  const viewingCart = route === "cart";
  const catalogCategory = /^catalog\/(\d+)$/.exec(route)?.[1];
  const viewingCatalog = route === "catalog" || catalogCategory !== undefined;
  const refresh = async () =>
    setCategories(await api<Category[]>(commerce + "/categories"));
  useEffect(() => {
    const scrollRestoration = history.scrollRestoration;
    history.scrollRestoration = "manual";
    const update = (event: HashChangeEvent) => {
      const previous = new URL(event.oldURL).hash;
      const current = new URL(event.newURL).hash;
      if (/^#catalog(?:\/\d+)?$/.test(previous)) {
        catalogScroll.current = matchMedia(mobileLayout).matches
          ? (content.current?.scrollTop ?? 0)
          : window.scrollY;
        catalogHref.current = previous;
      }
      if (/^#catalog(?:\/\d+)?$/.test(current) && current !== catalogHref.current)
        catalogScroll.current = 0;
      setRoute(routeName());
      accountMenu.current?.hidePopover();
    };
    const syncGuestCart = (event: StorageEvent) => {
      if (event.key === guestCartStorage || event.key === null)
        setGuestCart(readGuestCart());
    };
    window.addEventListener("hashchange", update);
    window.addEventListener("storage", syncGuestCart);
    refresh().catch((e) => notify(e.message));
    api<User>(identity + "/session")
      .then(setUser)
      .catch((e) => {
        if (e.status !== 401) notify(e.message);
      })
      .finally(() => setReady(true));
    return () => {
      history.scrollRestoration = scrollRestoration;
      window.removeEventListener("hashchange", update);
      window.removeEventListener("storage", syncGuestCart);
    };
  }, [notify]);
  useLayoutEffect(() => {
    const top = viewingCatalog ? catalogScroll.current : 0;
    if (matchMedia(mobileLayout).matches) content.current?.scrollTo(0, top);
    else scrollTo(0, top);
  }, [route, viewingCatalog]);
  useEffect(() => {
    if (!user) {
      cartUser.current = null;
      setCart(emptyCart);
      return;
    }
    if (!guestCart && !viewingCart && cartUser.current === user.id) return;
    let valid = true;
    setCartLoadFailed(false);
    const load = async () => {
      if (!guestCart) return api<Cart>(commerce + "/cart");
      const { cart: merged, adjusted } = await api<{ cart: Cart; adjusted: boolean }>(
        commerce + "/cart/merges",
        "POST",
        {
          key: guestCart.key,
          items: Object.fromEntries(guestCart.items.map((line) => [line.id, line.quantity])),
        },
      );
      if (valid) {
        if (readGuestCart()?.key === guestCart.key)
          setGuestCart(writeGuestCart([]));
        if (adjusted) notify("Корзина обновлена с учётом наличия товаров.", "success");
      }
      return merged;
    };
    load()
      .then((c) => {
        if (valid) {
          const sameUser = cartUser.current === user.id;
          cartUser.current = user.id;
          setCart((previous) => (!sameUser || c.version >= previous.version ? c : previous));
        }
      })
      .catch((e) => {
        if (valid) {
          setCartLoadFailed(true);
          notify(e.message);
        }
      });
    return () => {
      valid = false;
    };
  }, [user, guestCart, viewingCart, cartRetry, notify]);
  useEffect(() => {
    if (!added) return;
    const timer = setTimeout(() => setAdded(null), 1500);
    return () => clearTimeout(timer);
  }, [added]);
  const run = (work: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    work()
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401 && route !== "login") {
          afterLogin.current = route;
          setUser(null);
          go("login");
        }
        notify(e.message || "Ошибка соединения");
      })
      .finally(() => {
        lock.current = false;
        setBusy(false);
      });
  };
  const add = (p: Product) => run(async () => {
    if (user) {
      if (guestCart) throw new Error("Сначала завершите перенос товаров в корзине");
      const current = await api<Cart>(commerce + "/cart");
      const quantity =
        (current.items.find((l) => l.id === p.id)?.quantity || 0) + 1;
      setCart(await api<Cart>(commerce + "/cart/items/" + p.id, "PUT", { quantity }));
    } else {
      const items = readGuestCart()?.items ?? [];
      const quantity = (items.find((l) => l.id === p.id)?.quantity || 0) + 1;
      const line = { id: p.id, name: p.name, image: p.image, price: p.price, available: p.available, quantity };
      setGuestCart(writeGuestCart([...items.filter((l) => l.id !== p.id), line]));
    }
    setAdded({ id: p.id, name: p.name });
    notify(p.name + " добавлен в корзину", "success");
  });
  const changeQuantity = async (id: number, quantity: number) => {
    if (user) {
      setCart(await api<Cart>(
        commerce + "/cart/items/" + id,
        quantity === 0 ? "DELETE" : "PUT",
        quantity === 0 ? undefined : { quantity },
      ));
    } else {
      const items = readGuestCart()?.items ?? [];
      setGuestCart(writeGuestCart(
        quantity === 0
          ? items.filter((line) => line.id !== id)
          : items.map((line) => line.id === id ? { ...line, quantity } : line),
      ));
    }
  };
  const visibleCart = user && !guestCart ? cart : guestCartView(guestCart);
  const count = visibleCart.items.reduce((s, l) => s + l.quantity, 0);
  const protectedRoute = ["orders", "admin"].includes(route);
  const magicToken = /^magic\/([A-Za-z0-9_-]{43})$/.exec(route)?.[1];
  const catalogActive = viewingCatalog || route.startsWith("product/");
  const canAdmin = can(user, "ui.admin_panel");
  const loginActive = route === "login" || Boolean(magicToken);
  const login = () => {
    afterLogin.current = route === "cart" ? "cart" : "orders";
  };
  const logout = () =>
    run(async () => {
      await api(identity + "/logout", "POST");
      accountMenu.current?.hidePopover();
      setUser(null);
      go("catalog");
    });
  let view;
  if (route === "home") view = <Landing categories={categories} />;
  else if (viewingCatalog) view = null;
  else if (!ready && (protectedRoute || route === "cart" || route === "login" || magicToken))
    view = <Empty>Загружаем магазин…</Empty>;
  else if (magicToken)
    view = (
      <MagicConfirm
        token={magicToken}
        run={run}
        onLogin={(account, next) => {
          history.replaceState(history.state, "", "/#" + next);
          setUser(account);
          setRoute(next);
        }}
      />
    );
  else if ((protectedRoute && !user) || route === "login")
    view = <Login run={run} next={protectedRoute ? route : afterLogin.current} />;
  else if (/^product\/\d+$/.test(route))
    view = (
      <Detail
        key={route}
        id={Number(route.split("/")[1])}
        backHref={catalogHref.current}
        categories={categories}
        initial={lastProducts.current.find(
          (p) => p.id === Number(route.split("/")[1]),
        )}
        add={add}
        added={added?.id === Number(route.split("/")[1])}
      />
    );
  else if (route === "cart" && user && (guestCart || cartUser.current !== user.id))
    view = (
      <Empty>
        {cartLoadFailed ? (
          <>
            <button onClick={() => setCartRetry((current) => current + 1)}>
              {guestCart ? "Повторить перенос" : "Повторить загрузку"}
            </button>
          </>
        ) : guestCart ? "Переносим товары в корзину аккаунта…" : "Загружаем корзину…"}
      </Empty>
    );
  else if (route === "cart")
    view = (
      <Basket
        cart={visibleCart}
        update={setCart}
        changeQuantity={changeQuantity}
        run={run}
        user={user}
        signIn={() => {
          login();
          go("login");
        }}
      />
    );
  else if (route === "orders") view = <Orders run={run} />;
  else if (route === "admin" && canAdmin && user)
    view = <AdminPanel categories={categories} refresh={refresh} run={run} user={user} busy={busy} />;
  else
    view = (
      <Empty>
        Страница недоступна. <a href="#catalog">Перейти в каталог</a>
      </Empty>
    );
  return (
    <>
      <header className="desktopHeader">
        <nav aria-label="Основная навигация">
          <a className="brand" href="#home" aria-label="Forma — главная"
            aria-current={route === "home" ? "page" : undefined}>
            <span className="brandMark" />
            <b>forma</b>
          </a>
          <div className="navlinks">
            <a aria-current={catalogActive ? "page" : undefined} href="#catalog">
              Каталог
            </a>
            {user && <a href="#orders" aria-current={route === "orders" ? "page" : undefined}>Заказы</a>}
            {canAdmin && (
              <a href="#admin" aria-current={route === "admin" ? "page" : undefined}>Управление</a>
            )}
          </div>
          <div className="account">
            {user ? (
              <>
                <a href="#orders" className="accountName" aria-label={user.name}>
                  <Icon name="user" />
                  <span>{user.name}</span>
                </a>
                <button className="textBtn" onClick={logout}>
                  Выйти
                </button>
              </>
            ) : (
              <a href="#login" onClick={login} aria-current={loginActive ? "page" : undefined}>
                <Icon name="user" />
                Войти
              </a>
            )}
            <a href="#cart" aria-current={viewingCart ? "page" : undefined}
              aria-label={"Корзина, товаров " + count}>
              <Icon name="bag" />
              <span className="bagNum">{count}</span>
            </a>
          </div>
        </nav>
      </header>
      <main ref={content} aria-busy={busy}>
        <div hidden={!viewingCatalog}>
          <Catalog
            active={viewingCatalog}
            selectedCategory={viewingCatalog ? Number(catalogCategory ?? 0) : undefined}
            categories={categories}
            add={add}
            addedId={added?.id}
            remember={remember}
          />
        </div>
        {view}
      </main>
      <nav className="mobileBar" aria-label="Основная навигация">
        <a href="#home" aria-current={route === "home" ? "page" : undefined}>
          <Icon name="home" size={21} />
          <span>Главная</span>
        </a>
        <a href="#catalog" aria-current={catalogActive ? "page" : undefined}>
          <Icon name="catalog" size={21} />
          <span>Каталог</span>
        </a>
        <a href="#orders" aria-current={route === "orders" ? "page" : undefined}>
          <Icon name="orders" size={21} />
          <span>Заказы</span>
        </a>
        <a
          href="#cart"
          aria-current={route === "cart" ? "page" : undefined}
          aria-label={"Корзина, товаров " + count}
        >
          <span className="mobileBag">
            <Icon name="bag" size={21} />
            {count > 0 && <span className="mobileCount">{count > 99 ? "99+" : count}</span>}
          </span>
          <span>Корзина</span>
        </a>
        {user ? (
          <button type="button" popoverTarget="mobile-account">
            <Icon name="user" size={21} />
            <span>Аккаунт</span>
          </button>
        ) : (
          <a
            href="#login"
            onClick={login}
            aria-current={loginActive ? "page" : undefined}
          >
            <Icon name="user" size={21} />
            <span>Войти</span>
          </a>
        )}
      </nav>
      {user && (
        <div ref={accountMenu} className="mobileAccount" id="mobile-account" popover="auto">
          <strong>{user.name}</strong>
          {canAdmin && (
            <a href="#admin" onClick={() => accountMenu.current?.hidePopover()}>
              Управление
            </a>
          )}
          <button className="textBtn" onClick={logout}>Выйти</button>
        </div>
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <ToastProvider><Shop /></ToastProvider>,
);
