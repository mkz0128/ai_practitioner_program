import { Link, useLocation } from "react-router-dom";
import { formatChartValue, formatTableValue, formatValue } from "../utils/formatValues";

function Table({ table, returnState }) {
  if (!table?.columns?.length) return null;
  const rows = (table.rows || []).slice(0, 20);
  return (
    <details className="attachment" open>
      <summary>
        {table.title || "資料結果"}（{table.row_count ?? rows.length} 筆）
      </summary>
      <div className="attachment-content">
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {table.columns.map((column) => (
                  <th key={column.key}>{column.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={index}>
                  {table.columns.map((column) => (
                    <td key={column.key}>
                      {row.detail_url && ["title_zh", "title", "拍品"].includes(column.key) ? (
                        <Link to={String(row.detail_url).replace(/^\/ui/, "")} state={returnState}>
                          {formatValue(row[column.key])}
                        </Link>
                      ) : column.key === "detail_url" && row[column.key] ? (
                        <Link to={String(row[column.key]).replace(/^\/ui/, "")} state={returnState}>查看詳細</Link>
                      ) : formatTableValue(row[column.key], column)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {(table.rows || []).length > rows.length && (
          <p className="more-rows">
            僅顯示前 {rows.length} 筆，完整結果共 {table.row_count} 筆。
          </p>
        )}
      </div>
    </details>
  );
}

function Chart({ chart, table }) {
  if (!chart?.encoding?.x || !chart.encoding?.y) return null;
  const rows = chart.data?.length ? chart.data : table?.rows || [];
  if (!rows.length) return null;
  const values = rows.map((row) => Number(row[chart.encoding.y]) || 0);
  const max = Math.max(...values, 1);

  if (chart.type === "line") {
    const width = 600;
    const height = 220;
    const padding = 24;
    const visibleRows = rows.slice(0, 20);
    const points = visibleRows.map((row, index) => {
      const value = Number(row[chart.encoding.y]) || 0;
      return {
        label: row[chart.encoding.x],
        value,
        x:
          visibleRows.length === 1
            ? width / 2
            : padding + (index / (visibleRows.length - 1)) * (width - padding * 2),
        y: padding + (height - padding * 2) * (1 - value / max),
      };
    });

    return (
      <details className="attachment" open>
        <summary>圖表：{chart.title}</summary>
        <div className="attachment-content">
          <div className="line-chart">
            <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={chart.title || "折線圖"}>
              <line className="line-chart-axis" x1={padding} y1={height - padding} x2={width - padding} y2={height - padding} />
              {points.length > 1 && (
                <polyline className="line-chart-path" points={points.map((point) => `${point.x},${point.y}`).join(" ")} />
              )}
              {points.map((point, index) => (
                <circle className="line-chart-point" cx={point.x} cy={point.y} r="5" key={`${point.label}-${index}`}>
                  <title>{`${point.label}: ${formatChartValue(point.value, chart.encoding.y_format)}`}</title>
                </circle>
              ))}
            </svg>
            <div className="line-chart-labels" style={{ gridTemplateColumns: `repeat(${points.length}, minmax(0, 1fr))` }}>
              {points.map((point, index) => (
                <span key={`${point.label}-${index}`}>
                  <strong>{formatChartValue(point.value, chart.encoding.y_format)}</strong>
                  {point.label}
                </span>
              ))}
            </div>
          </div>
        </div>
      </details>
    );
  }

  return (
    <details className="attachment" open>
      <summary>圖表：{chart.title}</summary>
      <div className="attachment-content">
        <div className="chart">
          {rows.slice(0, 20).map((row, index) => {
            const value = Number(row[chart.encoding.y]) || 0;
            const display = formatChartValue(value, chart.encoding.y_format);
            return (
              <div className="bar-row" key={index}>
                <span>{row[chart.encoding.x]}</span>
                <span className="bar-track">
                  <span
                    className="bar-fill"
                    style={{ width: `${Math.max(2, (value / max) * 100)}%` }}
                  />
                </span>
                <strong>{display}</strong>
              </div>
            );
          })}
        </div>
      </div>
    </details>
  );
}

function Images({ items, returnState }) {
  if (!items?.length) return null;
  return (
    <details className="attachment" open>
      <summary>拍品圖片（{items.length} 張）</summary>
      <div className="attachment-content">
        <div className="images">
          {items.map((image, index) => (
            <figure key={`${image.url}-${index}`}>
              {image.lot_id ? (
                <Link to={`/lots/${encodeURIComponent(image.lot_id)}`} state={returnState}>
                  <img src={image.url} alt={image.caption} loading="lazy" />
                </Link>
              ) : (
                <img src={image.url} alt={image.caption} loading="lazy" />
              )}
              <figcaption>{image.caption}</figcaption>
            </figure>
          ))}
        </div>
      </div>
    </details>
  );
}

export function DebugPanel({ debug }) {
  if (!debug) return null;
  return (
    <details className="attachment debug-panel" open>
      <summary>分析流程（可審計）</summary>
      <div className="attachment-content">
        <h4>Skills</h4>
        <ul className="trace-list">
          {debug.skills?.length ? (
            debug.skills.map((skill) => (
              <li key={skill.id || skill.name}>
                <strong>{skill.name || skill.id}</strong>
                <span>{skill.purpose || ""}</span>
              </li>
            ))
          ) : (
            <li>未使用額外 Skill</li>
          )}
        </ul>
        <h4>執行步驟</h4>
        <ol className="trace-list">
          {debug.trace?.length ? (
            debug.trace.map((step, index) => (
              <li className={`trace-${step.status || "done"}`} key={index}>
                <strong>{step.label}</strong>
                <span>{step.detail || ""}</span>
              </li>
            ))
          ) : (
            <li>沒有可顯示的步驟</li>
          )}
        </ol>
        {debug.sql?.length > 0 && (
          <>
            <h4>唯讀 SQL</h4>
            <div className="technical">
              {debug.sql.map((query, index) => (
                <pre key={index}>{query}</pre>
              ))}
            </div>
          </>
        )}
      </div>
    </details>
  );
}

export default function ResponseBlocks({ response }) {
  const location = useLocation();
  const returnState = {
    returnTo: `${location.pathname}${location.search}`,
    returnLabel: "返回研究對話",
  };
  const tables = new Map(
    (response.blocks || [])
      .filter((block) => block.type === "table")
      .map((block) => [block.id, block.data]),
  );
  return (
    <>
      {(response.blocks || []).map((block, index) => {
        if (block.type === "table")
          return <Table key={block.id || index} table={block.data} returnState={returnState} />;
        if (block.type === "chart")
          return (
            <Chart
              key={block.id || index}
              chart={block.data}
              table={tables.get(block.data?.data_table_id)}
            />
          );
        if (block.type === "image")
          return <Images key={block.id || index} items={block.data?.items} returnState={returnState} />;
        if (block.type === "kpi")
          return (
            <div className="kpi" key={block.id || index}>
              <strong>{block.title}</strong>
              <span>
                {formatValue(block.data?.value)}
                {block.data?.unit ? <small>{block.data.unit}</small> : null}
              </span>
            </div>
          );
        return null;
      })}
      <DebugPanel debug={response.debug} />
      {(response.warnings || []).map((warning, index) => (
        <div className="notice" key={index}>
          {warning}
        </div>
      ))}
    </>
  );
}
