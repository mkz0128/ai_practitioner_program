export function formatValue(value) {
  return typeof value === "number"
    ? new Intl.NumberFormat("zh-TW").format(value)
    : (value ?? "—");
}

export function formatTableValue(value, column) {
  if (value == null) return "—";
  if (column?.type === "year") return String(value);
  if (column?.type === "percent") return `${Number(value).toFixed(2)}%`;
  if (column?.type === "rmb") return `RMB ${new Intl.NumberFormat("zh-TW").format(value)}`;
  return formatValue(value);
}

export function formatChartValue(value, format) {
  return format === "0.00%" ? `${Number(value).toFixed(2)}%` : formatValue(value);
}
