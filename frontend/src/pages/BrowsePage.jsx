import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { fetchLots } from "../api.js";
import LotCard from "../components/LotCard.jsx";
import { asset } from "../utils/assets.js";

const categories = ["全部", "法書", "陶瓷器", "玉器", "繪畫", "銅器"];

export default function BrowsePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const category = searchParams.get("category") || "全部";
  const sort = searchParams.get("sort") === "price_desc" ? "price_desc" : "recent";
  const [payload, setPayload] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const returnTo = useMemo(() => `/browse?${searchParams.toString()}`, [searchParams]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    fetchLots({ category: category === "全部" ? undefined : category, sort, limit: 24, signal: controller.signal })
      .then(setPayload)
      .catch((reason) => {
        if (reason.name !== "AbortError") setError(reason.message || "拍品載入失敗");
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [category, sort]);

  const update = (next) => {
    const params = new URLSearchParams(searchParams);
    Object.entries(next).forEach(([key, value]) => {
      if (!value || value === "全部") params.delete(key);
      else params.set(key, value);
    });
    setSearchParams(params);
  };

  return (
    <main className="browse-page" id="top">
      <Link className="back-button" to="/"><img src={asset("back.svg")} alt="" /> 返回首頁</Link>
      <header className="browse-header">
        <p className="kicker">AUCTION LOTS</p>
        <h1>{category === "全部" ? "拍品瀏覽" : category}</h1>
        <p>目前條件共 {payload?.total?.toLocaleString("zh-TW") || "—"} 件成交拍品，下方顯示前 24 件。</p>
      </header>
      <div className="browse-toolbar">
        <div className="filters" aria-label="類別篩選">
          <img src={asset("filter.svg")} alt="" />
          {categories.map((item) => (
            <button type="button" className={category === item ? "selected" : ""} onClick={() => update({ category: item })} key={item}>{item}</button>
          ))}
        </div>
        <label>排序
          <select value={sort} onChange={(event) => update({ sort: event.target.value })}>
            <option value="recent">最近成交</option>
            <option value="price_desc">成交價由高到低</option>
          </select>
        </label>
      </div>
      {loading && <div className="empty">拍品載入中…</div>}
      {error && <div className="empty"><strong>{error}</strong></div>}
      {!loading && !error && (
        <div className="lot-grid">
          {(payload?.items || []).map((lot) => (
            <LotCard lot={lot} key={lot.lot_id} returnTo={returnTo} returnLabel={`返回${category === "全部" ? "拍品" : category}列表`} />
          ))}
        </div>
      )}
      {!loading && !error && !payload?.items?.length && <div className="empty">沒有符合條件的拍品。</div>}
      {payload?.disclosure && <p className="home-disclosure">{payload.disclosure}</p>}
    </main>
  );
}
