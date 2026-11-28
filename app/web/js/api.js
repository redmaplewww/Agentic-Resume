// 后端接口。普通请求返回 JSON；对话用 fetch 流读取 SSE。

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data || {};
  }
}

async function request(url, options = {}) {
  let res;
  try {
    res = await fetch(url, options);
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new ApiError("连不上服务器，请检查服务是否在运行", 0, {});
  }
  const type = res.headers.get("content-type") || "";
  const data = type.includes("json") ? await res.json().catch(() => ({})) : await res.text();
  if (!res.ok) {
    const detail = typeof data === "object" && data !== null ? data.detail || data.message || data.code : data;
    throw new ApiError(typeof detail === "string" && detail ? detail : `请求失败（${res.status}）`, res.status, data);
  }
  return data;
}

const JSONHeaders = { "Content-Type": "application/json" };

export const api = {
  get: (url) => request(url),
  post: (url, body) => request(url, { method: "POST", headers: JSONHeaders, body: JSON.stringify(body || {}) }),
  put: (url, body) => request(url, { method: "PUT", headers: JSONHeaders, body: JSON.stringify(body || {}) }),
  upload: (url, formData) => request(url, { method: "POST", body: formData }),
};

/** 读 SSE 流；handlers 的键是事件名。 */
export async function streamChat(url, body, handlers, signal) {
  const res = await fetch(url, {
    method: "POST",
    headers: JSONHeaders,
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok) {
    let data = {};
    try {
      data = await res.json();
    } catch {
      /* 非 JSON 错误体 */
    }
    const detail = typeof data.detail === "string" ? data.detail : `请求失败（${res.status}）`;
    throw new ApiError(detail, res.status, data);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let event = "message";
  const dispatch = (line) => {
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      const raw = line.slice(5).trim();
      let data;
      try {
        data = JSON.parse(raw);
      } catch {
        data = { text: raw };
      }
      handlers[event]?.(data);
      event = "message";
    }
  };
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, idx).replace(/\r$/, "");
      buffer = buffer.slice(idx + 1);
      if (buffer.length > 1_000_000) break;
      dispatch(line);
    }
  }
  if (buffer.trim()) dispatch(buffer.trim().replace(/\r$/, ""));
}
