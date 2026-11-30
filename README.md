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
- 更新间隔默认 2 小时，可在集成「选项」中设为 1–24 小时。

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

泰能天然气平台通过微信 OAuth 登录，登录成功后会 302 跳转到：

```
http://cloudselfhelp-mobile.eslink.cc/#/index?token=<TOKEN>&opid=<OPID>
```

其中的 `token` 就是本集成需要的凭证。它无法在服务端自动刷新（见下方「关于 token 有效期」），所以需要你手动抓一次包取得。

### 方式一：安卓 + HttpCanary / Stream（手机本机抓包，最简单）

1. 在手机上安装抓包工具（安卓推荐 HttpCanary / Reqable，iOS 推荐 Stream / Thor）。
2. 安装并信任抓包工具的 CA 证书（按工具内引导完成）。
3. 打开抓包工具开始抓包。
4. 打开微信 → 进入「泰能天然气」公众号 → 点进「自助缴费 / 我的账户」等入口页面，等待页面加载出账户信息。
5. 回到抓包工具，筛选域名 `cloudselfhelp-mobile.eslink.cc`。
6. 找到跳转到 `/#/index?token=...&opid=...` 的那条请求（或 302 响应头 `Location`），复制 URL 中 `token=` 后面那串 32 位十六进制字符串。
   - 也可以直接找 `POST /cloudselfhelp/login` 请求，它的表单里 `token=...` 就是同一个值。

### 方式二：电脑 + Charles / Fiddler（手机走电脑代理）

1. 电脑安装 Charles 或 Fiddler，开启 HTTP 代理（记下电脑 IP 和端口，如 8888）。
2. 在 Charles 中启用 SSL 代理：`Proxy → SSL Proxying Settings`，添加 `*.eslink.cc`。
3. 手机 Wi‑Fi 设置里把代理指向电脑 IP + 端口。
4. 手机浏览器访问 `chls.pro/ssl`（Charles）安装并信任证书。
5. 微信里打开「泰能天然气」公众号进入自助缴费页面。
6. 在 Charles 的记录中找到 `cloudselfhelp-mobile.eslink.cc` 域名下跳转到 `/#/index?token=...` 的请求，复制 `token` 值。

### 填入集成

把复制到的 token 粘贴进集成配置的 token 输入框即可。

## 关于 token 有效期与重新认证

- token 会过期（服务端会话失效）。本集成**不能**自动续期：微信 OAuth 入口 `channel-wechatserver.eslink.cc/co/channel/oauth` 会 302 到 `open.weixin.qq.com`，获取新 `code` 必须在已登录微信的环境（微信 App 内）里完成，`opid` 只能标识用户、无法在后端换取新 token（旧 `code` 重放不会返回新 token）。因此服务端复用微信链接自动刷新 token 的方案不可行。
- token 失效时，集成会触发 Home Assistant 的**重新认证（reauth）**：设置页会出现「需要重新认证」的提醒，按提示重新抓一次包、填入新 token 即可恢复。

## 免责声明

- 本项目为非官方第三方集成，与泰能天然气有限公司及 eslink 无任何关联。
- 接口与加密方式来自对自有账号的抓包分析，仅供个人学习与自用；请勿用于任何商业或侵犯他人隐私的用途。
- 使用本集成产生的任何风险由使用者自行承担。请妥善保管你的 token，不要分享给他人或提交到公开仓库。
