# 泰能天然气 Home Assistant 集成

把泰能天然气（eslink 云自助平台）的燃气表数据接入 Home Assistant，定时拉取账户余额、表读数、用气量、剩余气量、电池电压、阶梯单价与最近账单，并暴露为传感器实体。每块绑定的燃气表会生成一个独立设备。

> 适用于通过微信公众号「泰能天然气」自助缴费平台（`cloudselfhelp-mobile.eslink.cc`）查询燃气表的用户。

## 功能

- 支持一个账号下的多块绑定表，每块表一个设备。
- 传感器：
  | 传感器 | 单位 | 说明 |
  | --- | --- | --- |
  | 账户余额 | CNY | 账户总余额 |
  | 表内余额 | CNY | 表内结算余额 |
  | 当月用气量 | m³ | 当月累计用量 |
  | 表读数 | m³ | 表累计读数，`device_class: gas` / `state_class: total_increasing`，可接入能源面板 |
  | 电池电压 | V | 物联网表电池电压（默认禁用，可手动启用） |
  | 剩余气量 | m³ | 阶梯周期内剩余气量 |
  | 当前阶梯单价 | CNY/m³ | 当前档单价，属性含三档阶梯价 |
  | 最近账单金额 | CNY | 最新一期扣费金额（feeDetailList 的 shouldFee 合计，充值记录不计入），`最新用量`、`逐月明细`、`充值记录`在属性中 |
  | 最近账单月份 | — | 最近账单对应的用气月份，如 `2026-11`。每月 1 日结算上个月用气，取账单日期前一天所在月；属性含账单日期、扣费日期 |
- 更新间隔默认 2 小时，可在集成「选项」中设为 1–24 小时。
- token 过期后传感器**保留上次的数值**，不会变成「不可用」；Home Assistant 重启时 token 已过期，也会从本地缓存恢复上次的数值。
- 提供一个 webhook 接收新 token：配合仓库里的 Shadowrocket 脚本，在 iPhone 上从公众号菜单打开泰能网页时自动把新 token 推给 HA，HA 校验通过后立即刷新数据（见「用 Shadowrocket 自动推送 token」）。

## 安装

要求 Home Assistant 2025.2.0 或更高版本。

### 通过 HACS（推荐）

1. HACS → 右上角菜单 → Custom repositories，添加本仓库地址，类别选 `Integration`。
2. 在 HACS 中搜索「泰能天然气」并安装。
3. 重启 Home Assistant。

### 手动安装

把 `custom_components/taineng_gas` 整个目录复制到你的 Home Assistant 配置目录下的 `custom_components/`，然后重启。

## 配置

1. 设置 → 设备与服务 → 添加集成 → 搜索「泰能天然气」。
2. 填入 **token**（见下方抓包教程）。
3. 提交后会自动发现该账号下所有绑定表并创建对应设备与传感器。

## 获取 token：抓包教程

泰能天然气平台通过微信 OAuth 登录。授权完成后，微信会访问回调地址：

```
GET https://channel-wechatserver.eslink.cc/co/channel/oauth/callback?menu=...&code=...&state=isvmode&appid=...
```

这个请求返回 **302**，响应头 `Location` 里带着 token：

```
Location: http://cloudselfhelp-mobile.eslink.cc/#/index?token=<TOKEN>&opid=<OPID>
```

其中的 `token`（32 位十六进制字符串）就是本集成需要的凭证。

> 注意：token 位于 URL 的 `#` 之后，浏览器跳转时**不会**把它发给服务器，所以在 `cloudselfhelp-mobile.eslink.cc` 的请求 URL 里是找不到 token 的。请按下面的位置去找。

token 能在两个位置找到，任选其一：

1. **（推荐）** `channel-wechatserver.eslink.cc` 域名下 `GET /co/channel/oauth/callback` 请求的 **响应头 `Location`**。
2. `oauth/callback` 之后紧接着的 `cloudselfhelp-mobile.eslink.cc` 域名 `POST` 接口（如 `/cloudselfhelp/login`、`/utility/en/userBind/getBindUserInfo`）的 **请求头 `token`**。只有刚走完 OAuth 的那一批请求带这个头；页面在没有重新授权的情况下刷新或跳转后，请求头里的 `token` 是空的。

首次添加集成时需要手动抓一次包取得 token；之后可以用 Shadowrocket 脚本自动推送（见下文）。

> 每次进入公众号页面都会重新走 OAuth。如果抓包时没看到 `oauth/callback` 请求，请彻底关闭公众号网页（或清理微信网页缓存）后重新进入。

### 方式一：安卓 + HttpCanary / Stream（手机本机抓包，最简单）

1. 在手机上安装抓包工具（安卓推荐 HttpCanary / Reqable，iOS 推荐 Stream / Thor）。
2. 安装并信任抓包工具的 CA 证书（按工具内引导完成）。
3. 打开抓包工具开始抓包。
4. 打开微信 → 进入「泰能天然气」公众号 → 点进「自助缴费 / 我的账户」等入口页面，等待页面加载出账户信息。
5. 回到抓包工具，筛选域名 `channel-wechatserver.eslink.cc`。
6. 找到 `GET /co/channel/oauth/callback?...` 这条请求（状态码 302），查看**响应头**里的 `Location`，复制 `token=` 后面那串 32 位十六进制字符串（到 `&opid` 之前为止）。
   - 备选：筛选域名 `cloudselfhelp-mobile.eslink.cc`，打开 `oauth/callback` 之后最早的几条 `POST` 请求（如 `/cloudselfhelp/login`），在**请求头**里找到非空的 `token`，它就是同一个值。

### 方式二：电脑 + Charles / Fiddler（手机走电脑代理）

1. 电脑安装 Charles 或 Fiddler，开启 HTTP 代理（记下电脑 IP 和端口，如 8888）。
2. 在 Charles 中启用 SSL 代理：`Proxy → SSL Proxying Settings`，添加 `*.eslink.cc`。
3. 手机 Wi‑Fi 设置里把代理指向电脑 IP + 端口。
4. 手机浏览器访问 `chls.pro/ssl`（Charles）安装并信任证书。
5. 微信里打开「泰能天然气」公众号进入自助缴费页面。
6. 在 Charles 左侧展开 `https://channel-wechatserver.eslink.cc` → `co/channel/oauth/callback`，切到 **Response → Headers**，找到 `Location`，复制其中 `token=` 后面的值（到 `&opid` 之前为止）。Fiddler 中同样选中该请求，在 Inspectors → Headers 的响应部分查看 `Location`。
   - 备选：展开 `http://cloudselfhelp-mobile.eslink.cc`，选中 `oauth/callback` 之后最早的 `POST` 请求（如 `cloudselfhelp/login`），在 **Request → Headers** 里复制非空的 `token` 值。
   - 如果 `channel-wechatserver.eslink.cc` 的请求显示为加密的 `CONNECT` 或 `<unknown>`，说明 SSL 代理没生效，请检查第 2 步与第 4 步（iOS 还需在「设置 → 通用 → 关于本机 → 证书信任设置」中开启完全信任）。

### 填入集成

把复制到的 token 粘贴进集成配置的 token 输入框即可。

## 关于 token 有效期与重新认证

- token 签发后约 **30 分钟**失效，重复用它登录**不会**延长有效期。本集成也**不能**在服务端自动续期：微信 OAuth 入口 `channel-wechatserver.eslink.cc/co/channel/oauth` 会 302 到 `open.weixin.qq.com`，获取新 `code` 必须在已登录微信的环境（微信 App 内）里完成，`opid` 只能标识用户、无法在后端换取新 token（旧 `code` 重放不会返回新 token）。
- 所以**每次拿到新 token 只能让 HA 立即刷新一次数据**。之后的定时轮询大多会因 token 过期而失败，此时：
  - 传感器保留最后一次成功取到的数值（数据同时缓存在 HA 的 `.storage/taineng_gas.<entry_id>`，重启后也能恢复；删除集成时一并删除）；
  - 集成仍按设定的间隔继续尝试，每次只多一次很快失败的登录请求；
  - 第一次发现过期时在日志里记一条 warning，之后不再重复；
  - **不再**弹出「需要重新认证」。只有完全没有历史数据可显示时（例如升级后第一次启动 token 就已过期、且还没有缓存），才会发起一次重新认证，作为手动填 token 的兜底。
- 推荐用下面的 Shadowrocket 脚本推送新 token；也可以随时在「需要重新认证」或重新添加集成时手动填入。

## 用 Shadowrocket 自动推送 token

思路：iPhone 上的 Shadowrocket 在你打开泰能公众号网页时，从网页自己发出的登录请求里取出刚签发的 token，POST 到 HA 的 webhook。HA 先用这个 token 实际登录泰能服务器验证，通过后才写入集成并立即刷新数据。脚本不用常驻：需要时打开 Shadowrocket，推送完关掉即可。

### 1. 在 HA 里查看 webhook ID

设置 → 设备与服务 → 泰能天然气 → **配置**（即集成选项）。表单说明里会显示：

- `webhook ID`：一串 64 位十六进制字符；
- `webhook 地址`：`<HA 地址>/api/webhook/<webhook ID>`。如果 HA 没有设置内部/外部地址，会显示为 `http://<HA地址>:8123/api/webhook/...`，自己把 HA 地址换进去。

旧版本升级上来的集成也会自动生成 webhook ID。webhook ID 相当于密码，不要分享给别人，也不要分享填好参数的模块。

### 2. 安装并信任 Shadowrocket 证书、开启 HTTPS 解密

1. Shadowrocket → 配置 → 点当前配置文件右侧的 ⓘ → **HTTPS 解密**，打开开关。
2. 点「证书」→ **生成新的 CA 证书** → **安装证书**，按提示在 iOS「设置」里安装描述文件（设置 → 已下载描述文件 → 安装）。
3. iOS「设置 → 通用 → 关于本机 → 证书信任设置」，对 Shadowrocket 的证书打开**完全信任**。

> 目前泰能的登录接口 `cloudselfhelp-mobile.eslink.cc/cloudselfhelp/login` 是 **HTTP 明文**，脚本读取它其实不依赖 HTTPS 解密。模块里仍为这个域名加了 MITM 主机名，以防平台以后改用 HTTPS；按上面步骤装好证书即可两种情况都覆盖。

### 3. 导入模块并填写参数

1. Shadowrocket → 配置 → **模块** → 右上角 ＋，填入模块地址：
   ```
   https://raw.githubusercontent.com/Kyle0820/ha-taineng-gas/main/shadowrocket/taineng_gas.sgmodule
   ```
   如果仓库是私有的或还没推送，可以把 `shadowrocket/taineng_gas.js` 和 `shadowrocket/taineng_gas.sgmodule` 传到手机，在 Shadowrocket 里用本地文件导入，并把模块里的 `script-path=` 改成脚本的本地文件名（或你自己能访问的 URL）。
2. 编辑模块，只改这一处：`argument=ha_url=http://homeassistant.local:8123&webhook_id=在这里填webhook_id`
   - `ha_url`：**手机能访问到的** HA 地址，例如 `http://192.168.1.10:8123` 或 `https://ha.example.com`（末尾不要带路径；带不带 `/` 都可以）。
   - `webhook_id`：第 1 步看到的 webhook ID。
3. 确认 Shadowrocket 让 HA 地址**直连**：局域网地址一般已被默认的 `IP-CIDR,192.168.0.0/16,DIRECT` 之类规则覆盖；如果 `ha_url` 是外网域名而且你的规则会把它走代理，给它加一条 `DOMAIN,ha.example.com,DIRECT`。

参数没填或填错时，打开泰能网页会收到「未配置」通知（60 秒内只提醒一次）。

### 4. 日常用法

1. 收到提醒后，打开 Shadowrocket 并连接。
2. 打开微信 → 「泰能天然气」公众号 → **点公众号底部菜单**进入自助缴费网页。页面一加载就会推送，不需要再点进个人资料等页面。
3. 看到「泰能天然气 · 推送成功」通知后，关闭 Shadowrocket。

通知含义：

| 通知 | 含义 |
| --- | --- |
| 推送成功：token 已更新，HA 已刷新数据 | 正常 |
| 推送成功：token 已更新，但 HA 刷新数据失败 | token 已写入，但刷新时出错，查看 HA 日志 |
| 推送成功：集成正在重新加载 | 之前没有任何数据，集成正用新 token 重新加载并创建传感器 |
| 推送失败：HA 没有返回集成响应 | HA 地址或 webhook ID 不对、集成没加载，或开启了「仅允许局域网推送」而手机不在局域网 |
| 推送失败：泰能服务器不认可这个 token | token 已过期，从公众号菜单重新进入一次 |
| 推送失败：无法连接 HA | 手机连不上 `ha_url`，检查地址、网络与直连规则 |

同一个 token 推送成功后不会再推；同一页面里连续触发、或推送失败后，60 秒内不会重复推送，避免反复刷新和通知刷屏。

### 必须从公众号菜单进入（依据抓包）

只有「刚走完微信授权跳转」的那次页面加载才带着新 token，所以**必须从公众号菜单点进网页**：

- 从菜单进入时，微信先访问 `channel-wechatserver.eslink.cc/co/channel/oauth/callback`，它 302 跳转到 `cloudselfhelp-mobile.eslink.cc/#/index?token=...`。随后页面首轮加载发出的所有接口请求（`/cloudselfhelp/login`、`getBindUserInfo`、`queryMeterInfo`、账单和个人中心类接口）请求头 `token` 都是这个新 token，`/cloudselfhelp/login` 的表单 `token=` 也是它，响应 `responseCode` 为 `100000`。脚本就挂在这条登录请求上：请求头 `token` 是 32 位十六进制、且登录成功时才推送。
- 抓包里同一次会话后面页面又加载了一次（从绑定页返回，没有重新走微信授权）：这一轮所有请求都**没有** `token` 请求头，`/cloudselfhelp/login` 的表单是空的 `token=`，但服务器仍返回 `100000`（靠之前的 `SESSION` cookie）。也就是说，接口调用成功并不代表手里有新 token。
- 因此：从微信浮窗、「最近使用」恢复页面，或在网页里返回、刷新、点进个人资料页，**都拿不到新 token**，脚本也不会推送。如果点了菜单仍没有推送，彻底关闭公众号网页后再从菜单进入一次。

### webhook 安全与「仅允许局域网推送」

- 默认**允许外网推送**：你可能在外面打开公众号；HA 如果没有外网地址，外网请求本来就到不了，限制没有意义；HA 如果有外网地址，限制会让你在外面推送时静默失败。
- 防护措施：webhook ID 是随机生成的 256 位值；只接受 POST；请求体不超过 1024 字节；`token` 必须正好是 32 位十六进制；写入前先用新 token 实际登录泰能服务器并查询绑定户，被拒绝就不写入。别人即使知道 webhook ID，也只能写入一个泰能服务器认可的有效 token。HA 返回的结果和日志里都不会出现完整 token。
- 如果只想在家里推送：集成「配置」里打开 **仅允许局域网推送 token**，保存后集成会自动重新加载。开启后来自外网的推送会被 HA 直接忽略（返回空响应，手机上提示「HA 没有返回集成响应」）。
- HA 侧不做「该打开公众号」的提醒；提醒请用 iOS 快捷指令等方式自行设置。

## 免责声明

- 本项目为非官方第三方集成，与泰能天然气有限公司及 eslink 无任何关联。
- 接口与加密方式来自对自有账号的抓包分析，仅供个人学习与自用；请勿用于任何商业或侵犯他人隐私的用途。
- 使用本集成产生的任何风险由使用者自行承担。请妥善保管你的 token，不要分享给他人或提交到公开仓库。
