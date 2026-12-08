import { FormEvent, ReactNode, useEffect, useId, useRef, useState } from "react";
import { api, Category, commerce, identity, Product, User } from "../api";
import { Field, Icon, Picture, Run, Select } from "../ui";
import { Row } from "./table";

export type ProductDetail = Product & Row;
export type CategoryDetail = Category & Row & { products: number };
export type AccountDetail = Row & {
  name: string; email: string | null; role: User["role"];
  yandex: boolean; version: number; created_at: string | null;
};

export type EditorProps = {
  run: Run;
  saved: (message: string, close?: boolean) => void;
};

export function Dialog({ title, children, close, busy }: {
  title: string; children: ReactNode; close: () => void; busy: boolean;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  useEffect(() => { panel.current?.showModal(); }, []);
  return (
    <dialog className="adminDialog" ref={panel} onCancel={(event) => {
      if (busy) event.preventDefault();
    }} onClose={(event) => {
      if (event.target === event.currentTarget) close();
    }} aria-labelledby="admin-dialog-title">
      <div className="adminDialogHeader">
        <h2 id="admin-dialog-title">{title}</h2>
        <button type="button" aria-label="Закрыть карточку" disabled={busy} onClick={() => panel.current?.close()}>
          <Icon name="x" size={18} />
        </button>
      </div>
      <div className="adminDialogBody">{children}</div>
    </dialog>
  );
}

export function EditorActions({ save = "Сохранить", remove, explanation }: {
  save?: string;
  remove?: () => void;
  explanation?: string;
}) {
  const [confirm, setConfirm] = useState(false);
  return (
    <div className="adminEditorActions">
      {confirm ? (
        <div className="adminConfirm">
          <strong>Переместить в архив?</strong>
          <p>{explanation}</p>
          <div>
            <button type="button" className="adminDanger" onClick={remove}>Подтвердить удаление</button>
            <button type="button" onClick={() => setConfirm(false)}>Оставить запись</button>
          </div>
        </div>
      ) : (
        <>
          {save && <button type="submit" className="primary">{save}</button>}
          {remove && <button type="button" className="adminDanger" onClick={() => setConfirm(true)}>Удалить</button>}
        </>
      )}
    </div>
  );
}

export function Archived() {
  return <p className="adminHint" role="status">Запись в архиве. Доступен просмотр.</p>;
}

export function ProductEditor({ item, categories, run, saved }: EditorProps & {
  item?: ProductDetail;
  categories: Category[];
}) {
  const initialSpecs = Object.entries(item?.specs ?? {}).map(([name, value], id) => ({ id, name, value }));
  const nextId = useRef(initialSpecs.length);
  const [specs, setSpecs] = useState(initialSpecs);
  const [file, setFile] = useState<File>();
  const fileInput = useRef<HTMLInputElement>(null);
  const fileHint = useId();
  const [preview, setPreview] = useState("");
  const [removeImage, setRemoveImage] = useState(false);
  const archived = Boolean(item?.archived_at);
  useEffect(() => {
    if (!file) {
      setPreview("");
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  const image = preview || (!removeImage ? item?.image : "");

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    run(async () => {
      const pairs = specs.map(({ name, value }) => [name.trim(), value.trim()] as const)
        .filter(([name, value]) => name || value);
      if (pairs.some(([name, value]) => !name || !value)) {
        throw new Error("Заполните название и значение каждой характеристики");
      }
      if (new Set(pairs.map(([name]) => name.toLocaleLowerCase())).size !== pairs.length) {
        throw new Error("Названия характеристик должны быть уникальными");
      }
      let image = removeImage ? "" : item?.image ?? "";
      if (file) {
        if (file.size > 8 * 1024 * 1024) throw new Error("Фотография должна быть не больше 8 МБ");
        image = (await api<{ image: string }>(commerce + "/admin/product-media", "POST", file)).image;
      }
      await api(commerce + "/products" + (item ? "/" + item.id : ""), item ? "PUT" : "POST", {
        sku: String(form.get("sku")),
        name: String(form.get("name")),
        category_id: Number(form.get("category")),
        description: String(form.get("description")),
        image,
        specs: Object.fromEntries(pairs),
        price: Math.round(Number(form.get("price")) * 100),
        stock: Number(form.get("stock")),
        active: form.has("active"),
        version: item?.version,
      });
      saved(item ? "Товар обновлён" : "Товар добавлен");
    });
  }

  return (
    <form className="adminForm" onSubmit={submit}>
      {archived && <Archived />}
      <fieldset disabled={archived}>
        <legend>Основные данные</legend>
        <Field label="Название товара" name="name" defaultValue={item?.name} placeholder="Например, iPhone 15" maxLength={200} required />
        <div className="adminFormGrid">
          <Field label="Артикул" name="sku" defaultValue={item?.sku} placeholder="IP15-128-BL" maxLength={64} required />
          <label className="field">Категория
            <Select name="category" defaultValue={item?.category_id ?? ""} required>
              <option value="" disabled>Выберите категорию</option>
              {item && !categories.some(({ id }) => id === item.category_id) && <option value={item.category_id}>Категория в архиве</option>}
              {categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}
            </Select>
          </label>
        </div>
        <label className="field">Описание
          <textarea name="description" rows={3} defaultValue={item?.description} maxLength={5000} required />
        </label>
      </fieldset>
      <fieldset disabled={archived}>
        <legend>Цена и остатки</legend>
        <div className="adminFormGrid">
          <Field label="Цена, ₽" name="price" type="number" step=".01" min=".01" max="1000000000" defaultValue={item ? item.price / 100 : ""} required />
          <Field label="Остаток на складе, шт." name="stock" type="number" min={item?.reserved ?? 0} max={1000000} defaultValue={item?.stock ?? 0} required />
        </div>
        {Boolean(item?.reserved) && <p className="adminHint">Зарезервировано {item?.reserved} шт.</p>}
        <label className="adminCheck"><input type="checkbox" name="active" defaultChecked={item?.active ?? true} /> Показывать в каталоге</label>
      </fieldset>
      <fieldset disabled={archived}>
        <legend>Фотография</legend>
        <div className="adminPhoto">
          <div className="adminThumb">{image ? <Picture src={image} name="Фото товара" /> :
            <span className="adminThumbEmpty"><Icon name="image" size={23} /><small>Нет фото</small></span>}</div>
          <div className="adminPhotoControls">
            <div className="adminFileRow">
              <label className="adminFilePicker">
                <input ref={fileInput} type="file" aria-describedby={fileHint}
                  accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp" onChange={(e) => {
                    if (e.target.files?.length) {
                      setFile(e.target.files[0]);
                      setRemoveImage(false);
                    }
                  }} />
                <Icon name="image" size={17} /> Выбрать файл
              </label>
              {file && <span className="adminFilename" title={file.name}>{file.name}</span>}
            </div>
            <small id={fileHint}>JPG, PNG или WebP, до 8 МБ</small>
            {file && <button type="button" className="adminTextButton" onClick={() => {
              setFile(undefined);
              if (fileInput.current) fileInput.current.value = "";
            }}>Сбросить выбор</button>}
            {item?.image && !removeImage && !file && <button type="button" className="adminTextButton" onClick={() => setRemoveImage(true)}>Убрать фото</button>}
            {removeImage && <button type="button" className="adminTextButton" onClick={() => setRemoveImage(false)}>Оставить прежнее</button>}
          </div>
        </div>
      </fieldset>
      <fieldset disabled={archived}>
        <legend>Характеристики</legend>
        {specs.map(({ id, name, value }, i) => (
          <div className="adminSpec" key={id}>
            <Field label={`Характеристика ${i + 1}`} placeholder="Например, Память" value={name} maxLength={100}
              onChange={(e) => setSpecs((list) => list.map((row) => row.id === id ? { ...row, name: e.target.value } : row))} />
            <Field label={`Значение ${i + 1}`} placeholder="Например, 128 ГБ" value={value} maxLength={300}
              onChange={(e) => setSpecs((list) => list.map((row) => row.id === id ? { ...row, value: e.target.value } : row))} />
            <button type="button" aria-label={`Удалить характеристику ${i + 1}`} onClick={() => setSpecs((list) => list.filter((row) => row.id !== id))}>
              <Icon name="x" size={16} />
            </button>
          </div>
        ))}
        <button type="button" disabled={specs.length >= 60} onClick={() => {
          const id = nextId.current++;
          setSpecs((list) => [...list, { id, name: "", value: "" }]);
        }}><Icon name="plus" size={16} /> Добавить характеристику</button>
      </fieldset>
      {!archived && <EditorActions save={item ? "Сохранить" : "Создать товар"}
        explanation="Товар исчезнет из каталога. Позиции оформленных заказов сохранятся."
        remove={item ? () => run(async () => {
          await api(commerce + "/admin/products/" + item.id + "?version=" + item.version, "DELETE");
          saved("Товар перемещён в архив");
        }) : undefined} />}
    </form>
  );
}

export function CategoryEditor({ item, run, saved }: EditorProps & { item?: CategoryDetail }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = new FormData(event.currentTarget).get("name");
    run(async () => {
      await api(commerce + "/categories" + (item ? "/" + item.id : ""), item ? "PUT" : "POST", { name, version: item?.version });
      saved(item ? "Категория обновлена" : "Категория добавлена");
    });
  }
  return <form className="adminForm" onSubmit={submit}>
    {item?.archived_at && <Archived />}
    <fieldset disabled={Boolean(item?.archived_at)}>
      <legend>Основные данные</legend>
      <Field label="Название категории" name="name" defaultValue={item?.name} placeholder="Например, Аксессуары" maxLength={100} required />
      {item && <p className="adminHint">Товаров в категории: {item.products}</p>}
      {Boolean(item?.products) && <p className="adminHint">Для удаления сначала перенесите или архивируйте товары.</p>}
    </fieldset>
    {!item?.archived_at && <EditorActions save={item ? "Сохранить" : "Создать категорию"}
      explanation="Категория исчезнет из каталога и списка доступных категорий."
      remove={item && !item.products ? () => run(async () => {
        await api(commerce + "/categories/" + item.id + "?version=" + item.version, "DELETE");
        saved("Категория перемещена в архив");
      }) : undefined} />}
  </form>;
}

export function UserEditor({ item, actor, run, saved }: EditorProps & { item: AccountDetail; actor: User }) {
  const own = actor.id === item.id;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    run(async () => {
      await api(identity + "/admin/users/" + item.id, "PUT", {
        name: fields.get("name"), role: own ? item.role : fields.get("role"), version: item.version,
      });
      saved("Пользователь обновлён");
    });
  }
  return <form className="adminForm" onSubmit={submit}>
    {item.archived_at && <Archived />}
    <fieldset disabled={Boolean(item.archived_at)}>
      <legend>Профиль</legend>
      <Field label="Имя пользователя" name="name" defaultValue={item.name} maxLength={150} required />
      <label className="field">Роль
        <Select name="role" disabled={own} defaultValue={item.role}>
          <option value="customer">Покупатель</option>
          <option value="admin">Администратор</option>
        </Select>
      </label>
    </fieldset>
    <dl className="adminFacts">
      <div><dt>Почта для входа</dt><dd>{item.email || "Не указана"}</dd></div>
      <div><dt>Яндекс ID</dt><dd>{item.yandex ? "Подключён" : "Не подключён"}</dd></div>
    </dl>
    {!item.archived_at && <EditorActions explanation="Аккаунт потеряет доступ к магазину. История его заказов сохранится."
      remove={!own ? () => run(async () => {
        await api(identity + "/admin/users/" + item.id + "?version=" + item.version, "DELETE");
        saved("Пользователь перемещён в архив");
      }) : undefined} />}
  </form>;
}
