/**
 * 统一时间格式化工具
 * 支持 ISO 字符串、秒级/毫秒级 Unix 时间戳转换为标准格式: YYYY-MM-DD HH:mm:ss
 */
export function formatDateTime(dateVal?: string | number | null): string {
  if (!dateVal) return "-";
  try {
    let d: Date;
    if (typeof dateVal === "number") {
      d = new Date(dateVal < 1e11 ? dateVal * 1000 : dateVal);
    } else if (!isNaN(Number(dateVal)) && !dateVal.includes("-") && !dateVal.includes("T")) {
      const num = Number(dateVal);
      d = new Date(num < 1e11 ? num * 1000 : num);
    } else {
      d = new Date(dateVal);
    }
    if (isNaN(d.getTime())) return String(dateVal);
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    const hours = String(d.getHours()).padStart(2, "0");
    const minutes = String(d.getMinutes()).padStart(2, "0");
    const seconds = String(d.getSeconds()).padStart(2, "0");
    return `${year}-${month}-${day} ${hours}:${minutes}:${seconds}`;
  } catch {
    return String(dateVal);
  }
}
