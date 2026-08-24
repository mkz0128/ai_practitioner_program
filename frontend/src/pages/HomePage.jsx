import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import LotCard from "../components/LotCard.jsx";
import { fetchHome } from "../api.js";
import { suggestions } from "../data/auctionData.js";
import { asset } from "../utils/assets.js";

const categoryDescriptions = {
  法書: "書跡、法帖與墨蹟",
  陶瓷器: "歷代窯口與陶瓷工藝",
  玉器: "古玉、禮器與陳設",
  繪畫: "山水、人物與花鳥",
  銅器: "青銅禮器與金屬工藝",
};

function LotSection({ title, description, lots, sort }) {
  return (
    <section className="home-lot-section" aria-labelledby={`section-${sort}`}>
      <header className="home-section-header">
        <div>
          <p className="kicker">拍賣資料</p>
          <h2 id={`section-${sort}`}>{title}</h2>
          <span>{description}</span>
        </div>
        <Link to={`/browse?sort=${sort}`}>查看全部 →</Link>
      </header>
      <div className="lot-grid">
        {lots.slice(0, 4).map((lot) => (
          <LotCard lot={lot} key={lot.lot_id} returnTo="/" returnLabel="返回首頁" />
        ))}
      </div>
    </section>
  );
}

export default function HomePage() {
  const navigate = useNavigate();
  const [home, setHome] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetchHome({ signal: controller.signal })
      .then(setHome)
      .catch((reason) => {
        if (reason.name !== "AbortError") setError(reason.message || "首頁資料載入失敗");
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, []);

  const runAiSearch = (value = query) => {
    const question = value.trim();
    if (!question) return;
    navigate("/research", { state: { initialQuestion: question } });
  };

  return (
    <main id="top">
      <section className="hero" aria-labelledby="hero-title">
        <img className="hero-art" src={asset("landscape.png")} alt="中國山水畫長卷" />
        <div className="hero-content">
          <p className="kicker">AI 藝術品拍賣資料查詢</p>
          <h1 id="hero-title">以 AI 探索藝術市場</h1>
          <p className="hero-copy">用自然語言查詢歷年拍賣紀錄，進行類別、年代、作者與價格分析</p>
          <form className="searchbar" onSubmit={(event) => { event.preventDefault(); runAiSearch(); }}>
            <label>
              <img src={asset("search.svg")} alt="" />
              <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="例：2021 年成交價最高的前 3 件拍品" />
              <img src={asset("sparkle.svg")} alt="AI" />
            </label>
            <button className="gold-button" type="submit">AI 查詢</button>
          </form>
          <div className="prompt-chips">
            {suggestions.map((suggestion) => (
              <button type="button" onClick={() => runAiSearch(suggestion)} key={suggestion}>{suggestion}</button>
            ))}
          </div>
        </div>
      </section>

      <div className="home-content">
        {home?.market_summary && (
          <div className="home-summary" aria-label="資料庫範圍">
            <span>資料庫共 {home.market_summary.total_lots.toLocaleString("zh-TW")} 件拍品</span>
            <span>2020–2025 年</span>
            <span>5 大類別</span>
          </div>
        )}

        <section className="category-discovery" aria-labelledby="category-title">
          <header className="home-section-header">
            <div>
              <p className="kicker">類別探索</p>
              <h2 id="category-title">從感興趣的拍品開始</h2>
              <span>查看每個類別的完整成交拍品。</span>
            </div>
          </header>
          <div className="category-grid">
            {(home?.top_categories || []).map((item) => (
              <Link className="category-card" to={`/browse?category=${encodeURIComponent(item.category)}&sort=recent`} key={item.category}>
                <strong>{item.category}</strong>
                <span>{categoryDescriptions[item.category] || "瀏覽拍品資料"}</span>
                <small>{item.total_lots.toLocaleString("zh-TW")} 件資料 →</small>
              </Link>
            ))}
          </div>
        </section>

        {loading && <div className="empty">首頁拍品載入中…</div>}
        {error && <div className="empty"><strong>{error}</strong><button type="button" onClick={() => window.location.reload()}>重新載入</button></div>}
        {!loading && !error && home && (
          <>
            <LotSection title="最近成交" description="依拍賣日期由新到舊" lots={home.recent_sales} sort="recent" />
            <LotSection title="高價成交" description="依人民幣成交價由高到低" lots={home.top_sales} sort="price_desc" />
          </>
        )}
        {home?.disclosure && <p className="home-disclosure">{home.disclosure}</p>}
      </div>
    </main>
  );
}
