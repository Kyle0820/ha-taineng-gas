/*
 * 泰能天然气 token 推送脚本（Shadowrocket，Surge 兼容 API）
 *
 * 类型：http-response，挂在 cloudselfhelp-mobile.eslink.cc/cloudselfhelp/login。
 * 从公众号菜单进入网页时，页面会带着刚签发的 token（请求头 token）调用登录接口；
 * 登录成功（responseCode == "100000"）后，把 token 推送到 Home Assistant 的 webhook。
 *
 * 参数（模块里的 argument）：ha_url=<HA 地址>&webhook_id=<集成选项里显示的 webhook ID>
 */

const NAME = "泰能天然气";
const STORE_KEY = "taineng_gas_push_state";
const CONFIG_WARN_KEY = "taineng_gas_config_warn";
const THROTTLE_MS = 60 * 1000;
const TOKEN_RE = /^[0-9a-fA-F]{32}$/;
const LOGIN_RE = /^https?:\/\/[^/]+\/cloudselfhelp\/login(?:[?#]|$)/;

const ERROR_TEXT = {
  invalid_payload: "token 格式不正确",
  payload_too_large: "请求体过大",
  invalid_auth: "泰能服务器不认可这个 token（可能已过期），请从公众号菜单重新进入",
  no_users: "这个 token 下没有绑定的燃气表",
  cannot_connect: "HA 连不上泰能服务器，请稍后重试",
  not_ready: "HA 里的泰能集成还没加载完成",
  unknown: "HA 处理时出错，请查看 HA 日志",
};
const NO_INTEGRATION_RESPONSE =
  "HA 没有返回集成响应：检查 HA 地址、webhook ID、集成是否已加载、是否开启了仅局域网推送";

let finished = false;
function finish() {
  if (finished) return;
  finished = true;
  $done({});
}

function log(msg) {
  console.log(`[${NAME}] ${msg}`);
}

function mask(value) {
  return `${String(value).slice(0, 4)}…(len=${String(value).length})`;
}

function header(headers, name) {
  if (!headers) return undefined;
  const target = name.toLowerCase();
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === target) return headers[key];
  }
  return undefined;
}

function parseArgs(raw) {
  const args = {};
  if (raw && typeof raw === "object") return Object.assign(args, raw);
  if (typeof raw !== "string") return args;
  for (const part of raw.split("&")) {
    const idx = part.indexOf("=");
    if (idx <= 0) continue;
    const key = part.slice(0, idx).trim();
    let value = part.slice(idx + 1).trim();
    try {
      value = decodeURIComponent(value);
    } catch (e) {
      // 保留原值
    }
    args[key] = value;
  }
  return args;
}

function readJSON(key) {
  try {
    const raw = $persistentStore.read(key);
    return raw ? JSON.parse(raw) : null;
  } catch (e) {
    return null;
  }
}

function writeJSON(key, value) {
  try {
    $persistentStore.write(JSON.stringify(value), key);
  } catch (e) {
    log(`写入本地状态失败: ${e}`);
  }
}

function notify(subtitle, body) {
  $notification.post(NAME, subtitle, body);
}

/** 从登录请求/响应里取出有效 token；不满足条件返回 null。 */
function extractToken() {
  if (typeof $request === "undefined" || typeof $response === "undefined") return null;
  if (!LOGIN_RE.test($request.url || "")) return null;
  const status = $response.status ?? $response.statusCode;
  if (Number(status) !== 200) return null;
  const token = header($request.headers, "token");
  if (typeof token !== "string" || !TOKEN_RE.test(token)) return null;
  let payload;
  try {
    payload = JSON.parse($response.body);
  } catch (e) {
    return null;
  }
  if (!payload || payload.responseCode !== "100000") return null;
  return token;
}

function loadConfig() {
  const args = parseArgs(typeof $argument === "undefined" ? undefined : $argument);
  const haUrl = String(args.ha_url || "").trim().replace(/\/+$/, "");
  const webhookId = String(args.webhook_id || "").trim();
  if (!/^https?:\/\/[^\s/]+/.test(haUrl) || !/^[A-Za-z0-9_-]{16,}$/.test(webhookId)) {
    return null;
  }
  return { haUrl, webhookId };
}

function describeResult(data) {
  if (data.result === "updated") {
    return data.refreshed
      ? "token 已更新，HA 已刷新数据"
      : "token 已更新，但 HA 刷新数据失败，请查看 HA 日志";
  }
  if (data.result === "reloading") return "token 已更新，集成正在重新加载";
  return `token 已推送（${data.result}）`;
}

function push(config, token, now) {
  writeJSON(STORE_KEY, { value: token, state: "pending", ts: now });
  const url = `${config.haUrl}/api/webhook/${config.webhookId}`;
  log(`推送 token ${mask(token)}`);
  $httpClient.post(
    {
      url,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
      timeout: 5,
    },
    (error, response, body) => {
      try {
        if (error) {
          writeJSON(STORE_KEY, { value: token, state: "fail", ts: Date.now() });
          notify(
            "推送失败",
            `无法连接 HA（${error}）：检查 HA 地址、手机网络，以及 Shadowrocket 是否让该地址直连`
          );
          return;
        }
        const status = response ? response.status ?? response.statusCode : undefined;
        let data = null;
        try {
          data = body ? JSON.parse(body) : null;
        } catch (e) {
          data = null;
        }
        if (data && data.ok === true) {
          writeJSON(STORE_KEY, { value: token, state: "ok", ts: Date.now() });
          log(`推送成功: ${data.result}`);
          if (data.result !== "unchanged") notify("推送成功", describeResult(data));
          return;
        }
        writeJSON(STORE_KEY, { value: token, state: "fail", ts: Date.now() });
        if (!data || typeof data !== "object" || data.ok !== false) {
          notify("推送失败", `${NO_INTEGRATION_RESPONSE}（HTTP ${status}）`);
          return;
        }
        notify("推送失败", ERROR_TEXT[data.error] || `HA 返回错误 ${data.error}（HTTP ${status}）`);
      } catch (e) {
        log(`处理 HA 响应出错: ${e}`);
      } finally {
        finish();
      }
    }
  );
}

function main() {
  const token = extractToken();
  if (!token) return finish();

  const now = Date.now();
  const config = loadConfig();
  if (!config) {
    const warned = readJSON(CONFIG_WARN_KEY);
    if (!warned || now - Number(warned.ts) >= THROTTLE_MS) {
      writeJSON(CONFIG_WARN_KEY, { ts: now });
      notify("未配置", "请在模块 argument 里填写 ha_url 和 webhook_id");
    }
    return finish();
  }

  const state = readJSON(STORE_KEY);
  if (state && state.value === token) {
    if (state.state === "ok") return finish();
    if (now - Number(state.ts) < THROTTLE_MS) return finish();
  }
  push(config, token, now);
}

try {
  main();
} catch (e) {
  log(`脚本出错: ${e}`);
  finish();
}
