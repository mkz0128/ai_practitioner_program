import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { fetchLot } from "../api.js";
import { asset } from "../utils/assets.js";

export default function LotDetailPage() {
  const { lotId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [payload, setPayload] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const returnTo = location.state?.returnTo || "/";
  const returnLabel = location.state?.returnLabel || "返回首頁";
  const goBack = () => navigate(returnTo);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    fetchLot(lotId, { signal: controller.signal })
      .then(setPayload)
      .catch((reason) => {
        if (reason.name !== "AbortError") setError(reason.message || "拍品資料載入失敗");
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [lotId]);

  if (loading) {
    return <main className="detail-page"><div className="empty">拍品資料載入中…</div></main>;
  }
  if (error || !payload?.lot) {
    return (
      <main className="detail-page">
        <div className="empty">
          <strong>{error || "找不到指定拍品"}</strong>
          <button type="button" onClick={goBack}>{returnLabel}</button>
        </div>
      </main>
    );
  }

  const lot = payload.lot;
  const facts = [
    ["拍賣行", lot.auction_house],
    ["拍賣日期", lot.auction_date],
    ["拍賣場次", lot.auction_event],
    ["拍賣地區", lot.auction_location],
    ["Lot 編號", lot.lot_number],
    ["估價範圍", `${lot.currency} ${Number(lot.estimate_low || 0).toLocaleString("zh-TW")}–${Number(lot.estimate_high || 0).toLocaleString("zh-TW")}`],
    ["成交價", lot.sold_price == null ? "未成交／價格待定" : `${lot.currency} ${Number(lot.sold_price).toLocaleString("zh-TW")}`],
    ["成交狀態", lot.sale_status],
  ];

  return (
    <main className="detail-page" id="top">
      <button className="back-button" type="button" onClick={goBack}>
        <img src={asset("back.svg")} alt="" /> {returnLabel}
      </button>
      <div className="detail-layout">
        <section className="detail-art-column" aria-label="拍品圖片與來源">
          <div className="detail-image">
            <img src={lot.image_url || asset("landscape.png")} alt={`${lot.era_or_artist}《${lot.title_zh}》`} />
          </div>
          <p className="lot-number">Lot {lot.lot_number} · {lot.lot_id}</p>
          <div className="source-card">
            <span>資料來源</span>
            <strong>故宮 Open Data 圖片／本專案拍賣資料</strong>
          </div>
        </section>
        <section className="detail-content" aria-labelledby="lot-title">
          <p className="detail-category">{lot.category}{lot.subcategory ? ` · ${lot.subcategory}` : ""}</p>
          <h1 id="lot-title">{lot.title_zh}</h1>
          <p className="detail-byline">{lot.era_or_artist}</p>
          <dl className="fact-grid">
            {facts.map(([label, value]) => (
              <div key={label}><dt>{label}</dt><dd>{value || "—"}</dd></div>
            ))}
          </dl>
          <div className="locked-insights">
            {["歷年成交紀錄", "同類別市場趨勢", "作者／年代分析"].map((label) => (
              <section className="insight-card" key={label}>
                <header><span>{label}</span><img src={asset("lock.svg")} alt="需要訂閱" /></header>
                <i /><i />
              </section>
            ))}
          </div>
          <Link className="gold-button detail-subscribe" to="/subscribe" state={{ from: `/lots/${lot.lot_id}` }}>
            <img src={asset("subscribe-lock.svg")} alt="" /> 訂閱以解鎖完整資訊
          </Link>
        </section>
      </div>
    </main>
  );
}
