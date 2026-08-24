import { Link } from "react-router-dom";

export default function LotCard({ lot, returnTo = "/", returnLabel = "返回首頁" }) {
  const lotId = lot.lot_id || lot.id;
  const title = lot.title_zh || lot.title || "未命名拍品";
  const artist = lot.era_or_artist || lot.artist || "資料不詳";
  const era = lot.era_name || lot.era || "";
  const image = lot.image_url || lot.image;
  const price = lot.sold_price != null
    ? `${lot.currency || "RMB"} ${Number(lot.sold_price).toLocaleString("zh-TW")}`
    : "未成交／價格待定";
  const house = lot.auction_house || lot.house || "—";
  const year = String(lot.auction_date || lot.year || "").slice(0, 4) || "—";
  return (
    <Link
      className="lot-card"
      to={`/lots/${encodeURIComponent(lotId)}`}
      state={{ returnTo, returnLabel }}
      aria-label={`查看${artist}《${title}》拍品明細`}
    >
      <div className="lot-image">
        <img src={image} alt={`${artist}《${title}》`} />
        <span className="lot-tag">{lot.category}</span>
      </div>
      <div className="lot-details">
        <h2>{title}</h2>
        <p>
          {artist} {era ? `· ${era}` : ""}
        </p>
        <strong>{price}</strong>
        <footer>
          <span>{house}</span>
          <span>{year}</span>
        </footer>
      </div>
    </Link>
  );
}
