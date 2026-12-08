import { Category } from "./api";
import { Icon } from "./ui";

const categoryVisuals = new Map([
  ["iPhone", { image: "ip17-256-blu.webp", tone: "phone" }],
  ["Mac", { image: "mba13-m5-512-sky.webp", tone: "mac" }],
  ["iPad", { image: "ipada11-m4-128-blu.webp", tone: "tablet" }],
  ["Apple Watch", { image: "watch11-42-jbk.webp", tone: "watch" }],
  ["AirPods", { image: "airpods-max2-mdn.webp", tone: "audio" }],
  ["Аксессуары", { image: "magic-mouse-usbc-wht.webp", tone: "accessory" }],
]);

export function Landing({ categories }: { categories: Category[] }) {
  const phones = categories.find(({ name }) => name === "iPhone");
  const featured = Array.from(categoryVisuals.keys()).flatMap(
    (name) => categories.filter((category) => category.name === name),
  );
  const categoryCards = [...featured, ...categories.filter(({ name }) => !categoryVisuals.has(name))];
  return (
    <>
      <section className="landingHero">
        <div className="landingCopy">
          <h1>Техника Apple<br />в <span>Forma</span></h1>
          <p>От iPhone и Mac до AirPods. Выберите модель и закажите с доставкой курьером или в пункт выдачи.</p>
          <a className="landingButton" href="#catalog">Перейти в каталог <Icon name="arrow" /></a>
        </div>
        <figure className="landingPhoto">
          <img
            src="/forma-iphone-editorial.webp"
            alt="iPhone 17 Pro в оранжевом цвете"
            fetchPriority="high"
          />
          <figcaption>
            <div><strong>iPhone 17 Pro</strong><span>Космический оранжевый</span></div>
            {phones && (
              <a href={"#catalog/" + phones.id} aria-label="Смотреть iPhone">
                <Icon name="arrow" />
              </a>
            )}
          </figcaption>
        </figure>
      </section>
      {categoryCards.length > 0 && (
        <section className="landingBrowse" aria-labelledby="landing-browse-title">
          <div className="detailSectionHead">
            <h2 id="landing-browse-title">Категории</h2>
            <a href="#catalog">Весь каталог <Icon name="arrow" size={17} /></a>
          </div>
          <div className="landingCategories">
            {categoryCards.map((category) => {
              const visual = categoryVisuals.get(category.name);
              return (
                <a key={category.id} className={visual?.tone ?? ""} href={"#catalog/" + category.id}>
                  <span>{category.name}</span>
                  {visual && <img src={"/products/" + visual.image} alt="" loading="lazy" />}
                  <span className="categoryArrow"><Icon name="arrow" size={18} /></span>
                </a>
              );
            })}
          </div>
        </section>
      )}
      <section className="landingBenefits" aria-label="Покупки в Forma">
        <article className="landingOriginal">
          <div className="originalSeal" aria-hidden="true"><Icon name="check" size={44} /></div>
          <h2>Только оригинальная<br />техника Apple</h2>
          <p>Сравните модели, цвета и объём памяти перед покупкой.</p>
        </article>
        <article className="landingDelivery">
          <Icon name="pin" size={36} />
          <h2>Курьером или<br />в пункт выдачи</h2>
          <p>Выберите удобный способ получения при оформлении заказа.</p>
        </article>
      </section>
      <section className="landingReviews" aria-labelledby="landing-reviews-title">
        <div className="landingReviewsTitle">
          <h2 id="landing-reviews-title">Отзывы</h2>
          <p>Демонстрационные примеры</p>
        </div>
        <div className="landingReviewGrid">
          <figure>
            <span className="reviewStars" aria-label="5 из 5">★★★★★</span>
            <blockquote>«Сразу нашёл нужный цвет iPhone и увидел, сколько штук есть в наличии.»</blockquote>
            <figcaption>Выбор iPhone</figcaption>
          </figure>
          <figure>
            <span className="reviewStars" aria-label="5 из 5">★★★★★</span>
            <blockquote>«Удобно, что пункт выдачи можно выбрать на карте, а статус потом видно в заказах.»</blockquote>
            <figcaption>Заказ в пункт выдачи</figcaption>
          </figure>
        </div>
      </section>
    </>
  );
}
