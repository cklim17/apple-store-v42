import { useCallback, useEffect, useRef, useState } from "react";
import { api, commerce, Category, Product, money, go } from "./api";
import { Empty, Field, Icon, Picture, Select } from "./ui";
import { useToast } from "./toast";

type Filters = {
  category: number;
  minimum: string;
  maximum: string;
  available: boolean;
};
const defaults: Filters = {
  category: 0,
  minimum: "",
  maximum: "",
  available: false,
};
type CatalogResponse = {
  items: Product[];
  next_cursor: string | null;
  total?: number;
};
type Results = {
  query: string;
  items: Product[];
  total: number;
  next: string | null;
};

function FilterPanel({
  categories,
  current,
  onApply,
  onClose,
}: {
  categories: Category[];
  current: Filters;
  onApply: (value: Filters) => void;
  onClose: () => void;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(current);
  const invalidRange =
    draft.minimum !== "" &&
    draft.maximum !== "" &&
    Number(draft.minimum) > Number(draft.maximum);
  useEffect(() => {
    const dialog = panel.current!;
    dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
    };
  }, []);
  const closing = useRef(false);
  const close = () => {
    const dialog = panel.current;
    if (!dialog || closing.current) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
      dialog.close();
      return;
    }
    closing.current = true;
    const animation = dialog.animate(
      [{ transform: "translateX(0)" }, { transform: "translateX(100%)" }],
      { duration: 125, easing: "ease-in", fill: "forwards" },
    );
    animation.onfinish = () => {
      if (dialog.open) dialog.close();
    };
  };
  return (
    <dialog
      ref={panel}
      id="catalog-filters"
      className="filterPanel"
      aria-labelledby="filters-title"
      onClose={onClose}
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
      onClick={(event) => {
        if (event.target !== panel.current) return;
        const rect = panel.current.getBoundingClientRect();
        if (
          event.clientX < rect.left ||
          event.clientX > rect.right ||
          event.clientY < rect.top ||
          event.clientY > rect.bottom
        )
          close();
      }}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (!invalidRange) {
            onApply(draft);
            close();
          }
        }}
      >
        <div className="filterHeading">
          <h2 id="filters-title">Фильтры</h2>
          <button
            type="button"
            className="closeFilter"
            aria-label="Закрыть фильтры"
            onClick={close}
          >
            <Icon name="x" size={16} />
          </button>
        </div>
        <label className="field">
          Категория
          <Select
            value={draft.category}
            onChange={(e) =>
              setDraft({ ...draft, category: Number(e.target.value) })
            }
          >
            <option value={0}>Все товары</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </label>
        <div className="priceRange">
          <Field
            label="Цена от, ₽"
            type="number"
            step="0.01"
            min="0"
            value={draft.minimum}
            onChange={(e) => setDraft({ ...draft, minimum: e.target.value })}
          />
          <Field
            label="Цена до, ₽"
            type="number"
            step="0.01"
            min="0"
            value={draft.maximum}
            onChange={(e) => setDraft({ ...draft, maximum: e.target.value })}
          />
        </div>
        {invalidRange && (
          <p className="rangeError" role="alert">
            Минимальная цена выше максимальной
          </p>
        )}
        <label className="stockFilter">
          <input
            type="checkbox"
            checked={draft.available}
            onChange={(e) =>
              setDraft({ ...draft, available: e.target.checked })
            }
          />
          В наличии
        </label>
        <div className="filterActions">
          <button type="button" onClick={() => setDraft(defaults)}>
            Сбросить
          </button>
          <button className="primary" disabled={invalidRange}>
            Применить
          </button>
        </div>
      </form>
    </dialog>
  );
}

type Props = {
  active: boolean;
  selectedCategory?: number;
  categories: Category[];
  add: (p: Product) => void;
  addedId?: number;
  remember: (items: Product[]) => void;
};
export function Catalog({ active, selectedCategory, categories, add, addedId, remember }: Props) {
  const notify = useToast();
  const [input, setInput] = useState(""),
    [q, setQ] = useState("");
  const [selection, setSelection] = useState({
    ...defaults, category: selectedCategory ?? 0,
  });
  const lastCategory = useRef(selectedCategory);
  const [panelOpen, setPanelOpen] = useState(false);
  const [data, setData] = useState<Results | null>(null),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false);
  const request = useRef<AbortController | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const { category, minimum, maximum, available } = selection;
  const filterCount =
    Number(!!category) + Number(!!(minimum || maximum)) + Number(available);
  const filtered = Boolean(q || filterCount);
  const params = new URLSearchParams({ q, available: String(available) });
  if (category) params.set("category", String(category));
  if (minimum) params.set("minimum", String(Math.round(Number(minimum) * 100)));
  if (maximum) params.set("maximum", String(Math.round(Number(maximum) * 100)));
  const query = params.toString();
  const current = data?.query === query ? data : null;
  const next = current?.next;

  useEffect(() => {
    if (selectedCategory === undefined || lastCategory.current === selectedCategory) return;
    lastCategory.current = selectedCategory;
    setSelection({ ...defaults, category: selectedCategory });
    setInput("");
    setQ("");
  }, [selectedCategory]);

  useEffect(() => {
    if (input === q) return;
    const timer = setTimeout(() => setQ(input), 120);
    return () => clearTimeout(timer);
  }, [input, q]);

  const load = useCallback(async (cursor: string | null) => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setError("");
    setLoading(true);
    const search = new URLSearchParams(query);
    if (cursor) search.set("cursor", cursor);
    try {
      const response = await api<CatalogResponse>(
        commerce + "/products?" + search,
        "GET",
        undefined,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setData((previous) => {
        if (controller.signal.aborted) return previous;
        if (cursor) {
          if (previous?.query !== query || previous.next !== cursor) return previous;
          return {
            ...previous,
            items: [...previous.items, ...response.items],
            next: response.next_cursor,
          };
        }
        // Keep the loaded tail if the refreshed first batch has the same keys.
        if (
          previous?.query === query &&
          previous.items.length > response.items.length &&
          previous.total === response.total &&
          response.items.every((product, i) => product.id === previous.items[i].id)
        ) {
          return {
            ...previous,
            items: [...response.items, ...previous.items.slice(response.items.length)],
          };
        }
        return {
          query,
          items: response.items,
          total: response.total ?? response.items.length,
          next: response.next_cursor,
        };
      });
    } catch (e) {
      if (!controller.signal.aborted) {
        const message = (e as Error).message;
        setError(message);
        notify(message);
      }
    } finally {
      if (request.current === controller) {
        request.current = null;
        setLoading(false);
      }
    }
  }, [query, notify]);

  useEffect(() => {
    if (!active) return;
    void load(null);
    return () => {
      request.current?.abort();
      request.current = null;
    };
  }, [active, load]);
  useEffect(() => {
    if (current) remember(current.items);
  }, [current, remember]);
  useEffect(() => {
    if (!active || !next || !sentinel.current || loading || error) return;
    let observing = true;
    const observer = new IntersectionObserver(
      (entries) => {
        if (observing && entries.some((entry) => entry.isIntersecting))
          void load(next);
      },
      { rootMargin: "0px 0px 360px" },
    );
    observer.observe(sentinel.current);
    return () => {
      observing = false;
      observer.disconnect();
    };
  }, [active, next, loading, error, load]);
  useEffect(() => {
    if (!active) setPanelOpen(false);
  }, [active]);
  const reset = () => {
    setInput("");
    setQ("");
    setSelection(defaults);
  };
  const featured =
    !filtered &&
    ["MBA13-M5-512-SKY", "MBP14-M5-1TB-BLK", "MBA-M3-256"]
      .map((sku) =>
        current?.items.slice(0, 20).find((product) => product.sku === sku),
      )
      .find(Boolean);
  return (
    <>
      {featured && (
        <section className="feature">
          <div className="featureCopy">
            <div className="eyebrow">Mac · Ноутбуки</div>
            <h1>{featured.name}</h1>
            <p>{Object.values(featured.specs).join("　/　")}</p>
            <button
              className="primary"
              onClick={() => go("product/" + featured.id)}
            >
              Посмотреть модель
            </button>
          </div>
          <div className="featureImage">
            <Picture src={featured.image} name={featured.name} />
          </div>
        </section>
      )}
      <div className="titleRow catalogTitle">
        <h2>Каталог Apple</h2>
        {current && <span className="count">{current.total}</span>}
      </div>
      <div className="toolbar">
        <div className="search">
          <Icon name="search" />
          <input
            aria-label="Поиск по названию"
            placeholder="Поиск по названию"
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
        </div>
        <button
          className="secondary"
          aria-haspopup="dialog"
          aria-expanded={panelOpen && active}
          onClick={() => setPanelOpen(true)}
        >
          <Icon name="filter" /> Фильтры
          {filterCount > 0 && (
            <span className="filterCount">{filterCount}</span>
          )}
        </button>
      </div>
      {panelOpen && active && (
        <FilterPanel
          categories={categories}
          current={selection}
          onApply={setSelection}
          onClose={() => setPanelOpen(false)}
        />
      )}
      {!current ? (
        <Empty>
          {error ? (
            <button onClick={() => void load(null)}>Повторить загрузку</button>
          ) : "Загружаем каталог…"}
        </Empty>
      ) : !current.items.length ? (
        <Empty>
          Товары не найдены. <button onClick={reset}>Сбросить фильтры</button>
        </Empty>
      ) : (
        <div className="grid">
          {current.items.map((p, index) => (
            <article className="card" key={p.id}>
              <a className="photo" href={"#product/" + p.id}>
                <Picture
                  src={p.image}
                  name={p.name}
                  loading={index < 3 ? "eager" : "lazy"}
                />
              </a>
              <div className="cardInfo">
                <small>
                  {categories.find((c) => c.id === p.category_id)?.name}
                </small>
                <h3>
                  <a href={"#product/" + p.id}>{p.name}</a>
                </h3>
                <div className="muted">
                  {Object.values(p.specs).slice(0, 2).join(" · ")}
                </div>
                <div className="cardFoot">
                  <div>
                    <strong>{money(p.price)}</strong>
                    <small>
                      {p.available
                        ? "В наличии · " + p.available + " шт."
                        : "Нет в наличии"}
                    </small>
                  </div>
                  <button
                    className="bag"
                    disabled={!p.available}
                    aria-label={"Добавить в корзину " + p.name}
                    onClick={() => add(p)}
                  >
                    <Icon name={addedId === p.id ? "check" : "plus"} />
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
      {next && (
        <div ref={sentinel} className="catalogMore">
          {error ? (
            <button onClick={() => void load(next)}>Повторить загрузку</button>
          ) : (
            <span role="status">{loading ? "Загружаем ещё…" : ""}</span>
          )}
        </div>
      )}
    </>
  );
}
export function Detail({
  id,
  backHref,
  categories,
  initial,
  add,
  added,
}: {
  id: number;
  backHref: string;
  categories: Category[];
  initial?: Product;
  add: (p: Product) => void;
  added: boolean;
}) {
  const notify = useToast();
  const [item, setItem] = useState<Product | null>(initial ?? null),
    [failed, setFailed] = useState(false),
    [related, setRelated] = useState<Product[]>([]);
  const categoryId = item?.category_id;
  const category = categories.find((entry) => entry.id === categoryId);
  useEffect(() => {
    let on = true;
    api<Product>(commerce + "/products/" + id)
      .then((p) => on && setItem(p))
      .catch((e) => {
        if (on) {
          setFailed(true);
          notify(e.message);
        }
      });
    return () => {
      on = false;
    };
  }, [id, notify]);
  useEffect(() => {
    if (!categoryId) return;
    const request = new AbortController();
    api<CatalogResponse>(commerce + "/products?category=" + categoryId, "GET", undefined, request.signal)
      .then(({ items }) => setRelated(items.filter((entry) => entry.id !== id).slice(0, 3)))
      .catch(() => {});
    return () => request.abort();
  }, [categoryId, id]);

  if (failed) return <Empty><a href="#catalog">Перейти в каталог</a></Empty>;
  if (!item) return <Empty>Загружаем товар…</Empty>;
  const specs = Object.entries(item.specs);
  const available = item.available > 0;
  return (
    <>
      <div className="detailPath">
        <a href={backHref} className="back"><Icon name="back" size={18} /> Назад</a>
        <nav className="breadcrumbs" aria-label="Путь к товару">
          <a href="#catalog">Каталог</a>
          {category && <>
            <Icon name="arrow" size={13} />
            <a href={"#catalog/" + category.id}>{category.name}</a>
          </>}
          <Icon name="arrow" size={13} />
          <span aria-current="page">{item.name}</span>
        </nav>
      </div>
      <section className="productDetail" aria-label={item.name}>
        <figure className="detailMedia">
          <div className="photo"><Picture src={item.image} name={item.name} /></div>
          <figcaption>Артикул {item.sku}</figcaption>
        </figure>
        <div className="detailSummary">
          <h1>{item.name}</h1>
          {item.description && <p>{item.description}</p>}
          <div className="detailPurchase">
            <div className="detailPrice">
              <strong>{money(item.price)}</strong>
              <span className={available ? "stockCount inStock" : "stockCount"}>
                {available ? "В наличии · " + item.available + " шт." : "Нет в наличии"}
              </span>
            </div>
            <button type="button" className="primary" disabled={!available} onClick={() => add(item)}>
              <Icon name={added ? "check" : "bag"} size={19} />
              {added ? "Добавлено" : "Добавить в корзину"}
            </button>
          </div>
          <div className="detailDelivery">
            <Icon name="pin" size={22} />
            <div>
              <strong>Доставка и самовывоз</strong>
              <p>Курьером или в пункт выдачи. Способ получения можно выбрать при оформлении.</p>
            </div>
          </div>
        </div>
      </section>
      {specs.length > 0 && (
        <section className="detailSpecs" aria-labelledby="product-specs">
          <h2 id="product-specs">Характеристики</h2>
          <dl>
            {specs.map(([name, value]) => (
              <div key={name}><dt>{name}</dt><dd>{value}</dd></div>
            ))}
          </dl>
        </section>
      )}
      {related.length > 0 && (
        <section className="relatedProducts" aria-labelledby="related-products">
          <div className="detailSectionHead">
            <h2 id="related-products">В этой категории</h2>
            <a href={"#catalog/" + categoryId}>Все товары <Icon name="arrow" size={16} /></a>
          </div>
          <div className="relatedGrid">
            {related.map((product) => (
              <a className="relatedProduct" href={"#product/" + product.id} key={product.id}>
                <span className="photo" aria-hidden="true"><Picture src={product.image} name="" loading="lazy" /></span>
                <strong>{product.name}</strong>
                <span>{money(product.price)}</span>
              </a>
            ))}
          </div>
        </section>
      )}
    </>
  );
}
