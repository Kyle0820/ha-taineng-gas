// Shadowrocket 脚本离线测试：node --test tests/shadowrocket/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import vm from "node:vm";

const here = path.dirname(fileURLToPath(import.meta.url));
const SCRIPT = readFileSync(path.join(here, "../../shadowrocket/taineng_gas.js"), "utf8");
const FIXTURES = JSON.parse(readFileSync(path.join(here, "fixtures/taineng_gas.json"), "utf8"));
const MODULE = readFileSync(path.join(here, "../../shadowrocket/taineng_gas.sgmodule"), "utf8");

const TOKEN = "0123456789abcdef0123456789abcdef";
const WEBHOOK_ID = "ab".repeat(32);
const ARG = `ha_url=http://192.168.1.10:8123&webhook_id=${WEBHOOK_ID}`;
const STORE_KEY = "taineng_gas_push_state";

const clone = (v) => JSON.parse(JSON.stringify(v));

/**
 * 在独立上下文里运行脚本。
 * reply(options) 返回 [error, response, body]，模拟 HA 的响应。
 */
async function run({
  fixture = "login_with_token",
  request,
  response,
  argument = ARG,
  store = new Map(),
  logs = [],
  reply = () => [null, { status: 200 }, JSON.stringify({ ok: true, result: "updated", refreshed: true })],
} = {}) {
  const fx = clone(FIXTURES[fixture]);
  const posts = [];
  const notifications = [];
  let doneCalls = 0;
  let resolveDone;
  const donePromise = new Promise((r) => (resolveDone = r));
  const ctx = {
    $request: request ?? fx.request,
    $response: response ?? fx.response,
    $argument: argument,
    $persistentStore: {
      read: (k) => (store.has(k) ? store.get(k) : null),
      write: (v, k) => {
        store.set(k, v);
        return true;
      },
    },
    $httpClient: {
      post: (options, cb) => {
        posts.push(clone(options));
        setImmediate(() => cb(...reply(options)));
      },
    },
    $notification: {
      post: (title, subtitle, body) => notifications.push({ title, subtitle, body }),
    },
    $done: (value) => {
      doneCalls += 1;
      resolveDone(value);
    },
    console: { log: (...a) => logs.push(a.join(" ")) },
  };
  if (argument === null) delete ctx.$argument; // 模拟未提供 argument
  vm.createContext(ctx);
  vm.runInContext(SCRIPT, ctx);
  const doneValue = await donePromise;
  await new Promise((r) => setTimeout(r, 20));
  const state = store.has(STORE_KEY) ? JSON.parse(store.get(STORE_KEY)) : null;
  return { posts, notifications, doneCalls, doneValue, state, store };
}

test("带 token 头的成功登录：推送一次并弹成功通知", async () => {
  const r = await run();
  assert.equal(r.doneCalls, 1);
  assert.equal(JSON.stringify(r.doneValue), "{}");
  assert.equal(r.posts.length, 1);
  const post = r.posts[0];
  assert.equal(post.url, `http://192.168.1.10:8123/api/webhook/${WEBHOOK_ID}`);
  assert.equal(post.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(post.body), { token: TOKEN });
  assert.equal(post.timeout, 5);
  assert.equal(r.notifications.length, 1);
  assert.equal(r.notifications[0].title, "泰能天然气");
  assert.equal(r.notifications[0].subtitle, "推送成功");
  assert.match(r.notifications[0].body, /已刷新/);
  assert.equal(r.state.value, TOKEN);
  assert.equal(r.state.state, "ok");
});

test("请求头名大小写不敏感，statusCode 兼容", async () => {
  const fx = clone(FIXTURES.login_with_token);
  delete fx.request.headers.token;
  fx.request.headers.Token = TOKEN;
  fx.response = { statusCode: 200, headers: fx.response.headers, body: fx.response.body };
  const r = await run({ request: fx.request, response: fx.response });
  assert.equal(r.posts.length, 1);
  assert.equal(r.doneCalls, 1);
});

test("ha_url 末尾的 / 被去掉，参数可 URL 编码", async () => {
  const r = await run({
    argument: `ha_url=${encodeURIComponent("https://ha.example.com/")}&webhook_id=${WEBHOOK_ID}`,
  });
  assert.equal(r.posts[0].url, `https://ha.example.com/api/webhook/${WEBHOOK_ID}`);
});

test("页面没走 OAuth 的二次加载（无 token 头、空 token=）不推送", async () => {
  const r = await run({ fixture: "login_reload_without_token" });
  assert.equal(r.posts.length, 0);
  assert.equal(r.notifications.length, 0);
  assert.equal(r.doneCalls, 1);
});

test("token 头为空或格式不对不推送", async () => {
  for (const bad of ["", TOKEN.slice(0, 31), TOKEN + "0", "g" + TOKEN.slice(1)]) {
    const fx = clone(FIXTURES.login_with_token);
    fx.request.headers.token = bad;
    const r = await run({ request: fx.request });
    assert.equal(r.posts.length, 0, bad);
    assert.equal(r.doneCalls, 1);
  }
});

test("登录响应 responseCode 非 100000 不推送", async () => {
  const r = await run({ fixture: "login_rejected" });
  assert.equal(r.posts.length, 0);
  assert.equal(r.doneCalls, 1);
});

test("响应不是 JSON 或状态码非 200 不推送", async () => {
  const fx = clone(FIXTURES.login_with_token);
  let r = await run({ response: { ...fx.response, body: "<html></html>" } });
  assert.equal(r.posts.length, 0);
  assert.equal(r.doneCalls, 1);
  r = await run({ response: { ...fx.response, status: 500 } });
  assert.equal(r.posts.length, 0);
  assert.equal(r.doneCalls, 1);
});

test("其他 URL 不推送", async () => {
  const fx = clone(FIXTURES.login_with_token);
  fx.request.url = "http://cloudselfhelp-mobile.eslink.cc/utility/en/userBind/getBindUserInfo";
  const r = await run({ request: fx.request });
  assert.equal(r.posts.length, 0);
  assert.equal(r.doneCalls, 1);
});

test("同一 token 已推送成功：不再推送", async () => {
  const store = new Map([[STORE_KEY, JSON.stringify({ value: TOKEN, state: "ok", ts: 0 })]]);
  const r = await run({ store });
  assert.equal(r.posts.length, 0);
  assert.equal(r.notifications.length, 0);
  assert.equal(r.doneCalls, 1);
});

test("pending/fail 60 秒内不重推，超过 60 秒可重推", async () => {
  for (const state of ["pending", "fail"]) {
    let store = new Map([[STORE_KEY, JSON.stringify({ value: TOKEN, state, ts: Date.now() - 1000 })]]);
    let r = await run({ store });
    assert.equal(r.posts.length, 0, state);
    assert.equal(r.doneCalls, 1);

    store = new Map([[STORE_KEY, JSON.stringify({ value: TOKEN, state, ts: Date.now() - 61000 })]]);
    r = await run({ store });
    assert.equal(r.posts.length, 1, state);
    assert.equal(r.doneCalls, 1);
  }
});

test("新 token 覆盖旧 token 的 ok 状态并推送", async () => {
  const store = new Map([[STORE_KEY, JSON.stringify({ value: "f".repeat(32), state: "ok", ts: Date.now() })]]);
  const r = await run({ store });
  assert.equal(r.posts.length, 1);
  assert.equal(r.state.value, TOKEN);
});

test("同一页面连续两次登录：第二次因 pending 跳过", async () => {
  const store = new Map();
  let pendingSeen = null;
  const r1 = await run({
    store,
    reply: () => {
      pendingSeen = JSON.parse(store.get(STORE_KEY)).state;
      return [null, { status: 200 }, JSON.stringify({ ok: true, result: "updated", refreshed: true })];
    },
  });
  assert.equal(pendingSeen, "pending");
  assert.equal(r1.posts.length, 1);
  const r2 = await run({ store });
  assert.equal(r2.posts.length, 0);
});

test("HA 返回 unchanged：记为成功但不弹通知", async () => {
  const r = await run({ reply: () => [null, { status: 200 }, JSON.stringify({ ok: true, result: "unchanged" })] });
  assert.equal(r.notifications.length, 0);
  assert.equal(r.state.state, "ok");
});

test("HA 返回 reloading / refreshed=false 的成功文案", async () => {
  let r = await run({ reply: () => [null, { status: 200 }, JSON.stringify({ ok: true, result: "reloading" })] });
  assert.match(r.notifications[0].body, /重新加载/);
  r = await run({
    reply: () => [null, { status: 200 }, JSON.stringify({ ok: true, result: "updated", refreshed: false })],
  });
  assert.equal(r.notifications[0].subtitle, "推送成功");
  assert.match(r.notifications[0].body, /刷新数据失败/);
});

test("HA 回 200 空 body（webhook 未注册/仅局域网）：失败通知", async () => {
  const r = await run({ reply: () => [null, { status: 200 }, ""] });
  assert.equal(r.notifications.length, 1);
  assert.equal(r.notifications[0].subtitle, "推送失败");
  assert.match(r.notifications[0].body, /webhook ID/);
  assert.match(r.notifications[0].body, /仅局域网/);
  assert.equal(r.state.state, "fail");
  assert.equal(r.doneCalls, 1);
});

test("HA 回 401 invalid_auth：失败通知", async () => {
  const r = await run({
    reply: () => [null, { status: 401 }, JSON.stringify({ ok: false, error: "invalid_auth" })],
  });
  assert.equal(r.notifications[0].subtitle, "推送失败");
  assert.match(r.notifications[0].body, /不认可/);
  assert.equal(r.state.state, "fail");
  assert.equal(r.doneCalls, 1);
});

test("HA 回非 JSON（例如反代错误页）：失败通知", async () => {
  const r = await run({ reply: () => [null, { statusCode: 502 }, "<html>Bad Gateway</html>"] });
  assert.equal(r.notifications[0].subtitle, "推送失败");
  assert.match(r.notifications[0].body, /HTTP 502/);
});

test("网络错误：失败通知", async () => {
  const r = await run({ reply: () => ["timeout", null, null] });
  assert.equal(r.notifications.length, 1);
  assert.equal(r.notifications[0].subtitle, "推送失败");
  assert.match(r.notifications[0].body, /无法连接 HA/);
  assert.equal(r.state.state, "fail");
  assert.equal(r.doneCalls, 1);
});

test("缺参数：弹「未配置」通知（60 秒节流）且不推送", async () => {
  for (const argument of [null, "", "ha_url=http://192.168.1.10:8123", "ha_url=http://x:8123&webhook_id=在这里填webhook_id"]) {
    const store = new Map();
    let r = await run({ argument, store });
    assert.equal(r.posts.length, 0);
    assert.equal(r.notifications.length, 1);
    assert.equal(r.notifications[0].subtitle, "未配置");
    assert.equal(r.doneCalls, 1);
    r = await run({ argument, store });
    assert.equal(r.notifications.length, 0);
    assert.equal(r.doneCalls, 1);
  }
});

test("通知与日志不含完整 token", async () => {
  const logs = [];
  const r = await run({ logs, reply: () => [null, { status: 401 }, JSON.stringify({ ok: false, error: "invalid_auth" })] });
  for (const n of r.notifications) assert.ok(!JSON.stringify(n).includes(TOKEN));
  assert.ok(logs.length > 0);
  for (const line of logs) assert.ok(!line.includes(TOKEN), line);
});

test("模块：脚本规则与 MITM 主机名", () => {
  assert.match(MODULE, /type=http-response/);
  assert.match(MODULE, /requires-body=1/);
  assert.match(MODULE, /pattern=\^https\?:\\\/\\\/cloudselfhelp-mobile\\\.eslink\\\.cc\\\/cloudselfhelp\\\/login/);
  assert.match(MODULE, /argument=ha_url=[^&\s]+&webhook_id=\S+/);
  assert.match(MODULE, /hostname = %APPEND% cloudselfhelp-mobile\.eslink\.cc/);
  const pattern = MODULE.match(/pattern=([^,]+),/)[1];
  const re = new RegExp(pattern);
  assert.ok(re.test(FIXTURES.login_with_token.request.url));
  assert.ok(!re.test("http://app.eslink.cc/cloudselfhelp/cloudselfhelp/login"));
});
