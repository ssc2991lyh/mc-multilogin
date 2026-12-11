# MCMultiLoginCompat（纯版）

> Bukkit / Spigot / Paper / Purpur 服务端的多账户正版登录兼容插件。

## 项目简介

让 bukkit 类服务器**同时支持正版玩家与多个 Yggdrasil（皮肤站）账号登录**，
而**不需要开启离线模式**（`online-mode=false`）。适用于你想让 LittleSkin /
自建 authlib-injector 玩家与正版玩家同服的场景。

本插件**只做多账户登录兼容**，不含任何进服门禁（QQ 验证码 / 群放行）。
需要门禁请另行安装独立项目 [`mc-verify-plugin`](https://github.com/ssc2991lyh/mc-verify-plugin)
（独立包 `net.wifil.mcverify`，指令 `/mcverify`）。两者是**两条互不捆绑的独立项目线**，
各装各的，互不依赖，不存在「联合版」。

## 特性

- **接管 `hasJoinedServer`**：正版 + 多 Yggdrasil 并存登录，无需关闭在线验证。
- **两种验证来源，任选其一（也可同时配）**：
  - **外部模式**：对接你已有的 `MC-MultiLogin-service`（在 `config.yml` 填 `api-url`）。
  - **自包含模式**：把验证逻辑直接内嵌进插件，靠 `config.json` 的 `method[]`
    配置，**无需再起任何外部 HTTP 服务**。
- **详细登录失败原因**：在 Netty 层拦截登录断开包，把原版笼统的
  `Authentication servers are down` 替换为认证服务返回的真实原因
  （名称重复 / 封禁 / 皮肤站不支持 / 登录过快等）。
- **名称重复自动改名重试**：认证返回 `DUPLICATE_NAME` 时，自动用返回的可用名
  重试一次，并把「原名 → 新名」记进 `renames.json`。
- **单 JAR 全版本兼容**：产物目标字节码 Java 8，`api-version: 1.13`，
  可在 1.8 ~ 最新 Purpur 上加载。

## 工作原理

```
MC 服  MCMultiLoginCompat（本插件，load: STARTUP 尽早启用）
  ├─ SessionServiceHook：动态代理包装会话服务接口，接管 hasJoinedServer
  │     → 正版 / 多 Yggdrasil 玩家并行验证，均通过才放行
  └─ LoginPipelineHook：Netty 登录通道注入
        → 拦截「登录阶段断开包」，把笼统错误替换为认证服务的真实原因
```

会话服务接口在 authlib 里改过一次名，插件两个名字都认：

| 服务端 | authlib | 接口全名 |
| --- | --- | --- |
| ≤ 26.2 | ≤ 7.x | `com.mojang.authlib.minecraft.MinecraftSessionService` |
| **26.3+** | **10.x** | **`com.mojang.authlib.minecraft.SessionService`** |

两个名字都不在时（Mojang 以后又改名），`ServerBridge` 会按结构自动识别：
从 `MinecraftServer` 持有的对象里找「声明了 `hasJoinedServer` 的字段」，
把它当会话服务接口用，因此不再依赖硬编码类名。

验证实际怎么跑（满足任一即接管登录，都不满足则安全 fail-open）：

- `config.yml` 配置了 `api-url` → 走外部 `MC-MultiLogin-service`（HTTP 请求）。
- `config.json` 有 `method[]` → 走内嵌 `VerifyService`（进程内，无需外部服务）。
- 两者都没有 → 插件只注册指令、不接管登录（避免服主误以为在验证）。

## 配置

### `config.yml`（插件主配置）

| 字段 | 说明 | 默认 |
| --- | --- | --- |
| `api-url` | 外部 `MC-MultiLogin-service` 某登录方式基础地址（即其 `method[].url`）。留空则不挂钩外部服务 | 空 |
| `auto-rename` | 认证返回 `DUPLICATE_NAME` 时，自动用返回的可用名重试一次并记入 `renames.json` | `true` |
| `request-timeout-seconds` | 每次验证请求超时（秒） | `10` |
| `shutdown-on-failure` | 会话代理安装失败时是否直接关闭服务器（宁可不开服也不裸奔） | `false` |
| `debug` | 是否输出每次被拦截登录的额外日志（调试用） | `false` |

### `config.json`（自包含验证，仅 `method[]` 模式用）

首次运行自动生成模板。为了**安全 fail-open**，默认 `method` 是**空数组**，
插件不会接管登录；需要自包含验证时，手动填入至少一个 method。

```json
{
  "apis": [
    { "id": "littleskin", "name": "LittleSkin", "root": "https://littleskin.cn/api/yggdrasil" },
    { "id": "original", "name": "Official" }
  ],
  "default": "original",
  "method": [
    {
      "url": "/login/my",
      "name": "myserver",
      "secret": "your_secret_key_here",
      "handles": ["littleskin", "original"]
    }
  ],
  "errorMessages": { "...": "..." }
}
```

- `method[]`：验证入口。空数组 = 不自包含验证。
- `handles`：该入口允许哪些皮肤站（与上方 `apis[].id` 对应）。
- `url` / `secret`：保留与原 Node 版 `MC-MultiLogin-service` 一致的字段语义，
  合并进插件后主要作 method 标识与缓存分目录用。
- 填好 `method[]` 后**重启**（或 `/multilogin reload`）即可启用自包含验证。

## 指令

`/multilogin <status|reload|renames>`（别名 `mlogin` / `mml`，权限 `mcmultilogin.admin`，默认 OP）

- `status`：查看会话代理 / Netty 注入状态与已配置验证来源。
- `reload`：热重载 `config.yml` 与 `config.json`（会话代理本身不受影响）。
- `renames`：查看「原名 → 新名」自动改名记录。

## 构建

```bash
# 需要 JDK 8+（产物目标字节码 Java 8，适配 1.8 ~ 最新服务端）
./gradlew build
# 产物：build/libs/mc-multilogin-compat-bukkit-<version>.jar
```

没有 Gradle（或本机 `~/.gradle` 为空、wrapper 要下 100MB+）时，用等价的两条命令，
产物与 `./gradlew build` 完全一致（同样做 Java 8 字节码校验）：

```bash
python tools/fetch-deps.py deps   # 按 POM 递归拉 paper-api/netty/gson 及其传递依赖
python tools/build-local.py       # javac --release 8 + jar + 校验 major=52
```

将 JAR 放入服务端 `plugins/` 重启即可。首次运行自动生成
`config.yml` / `config.json` / `renames.json`。

## 更新日志

### 2.1.0
- 适配 **MC 26.3 / authlib 10.x**：会话服务接口改名为
  `com.mojang.authlib.minecraft.SessionService`（旧名 `MinecraftSessionService` 已被删除）。
  2.0.0 在 26.3 上会打日志「找不到 MinecraftSessionService，authlib 结构异常」并放弃接管登录。
- 接口全名不再只认一个：先按候选名找，全不命中时按「谁声明了 `hasJoinedServer`」从
  `MinecraftServer` 结构反推，以后再改名也能自己找到。
- `hasJoinedServer` 返回值的构造增加 `(GameProfile, Set)` 两参兜底（单参构造消失时仍可组装）。
- 编译目标从 paper-api `26.1.2` 抬到 `26.3.build.271`；`/multilogin status` 与启动日志
  会打印实际使用的会话接口类型。

## 兼容矩阵（实测）

> 测法：官方 Purpur jar 起真实服务端，插件放入 `plugins/`，`online-mode=false`，
> `config.yml` 填一个 `api-url` 触发接管，看启动日志里「登录拦截已安装」与「Netty 注入」两行。

| 服务端 | MC 版本 | authlib | 会话接口 | 结果 |
| --- | --- | --- | --- | --- |
| Purpur | 26.1.2 | 7.0.63 | `MinecraftSessionService` | ✅ 代理装上 + Netty 注入 1 通道 |
| Purpur | 26.2 | 9.0.75 | `MinecraftSessionService` | ✅ 同上 |
| Purpur | 26.3 | 10.0.77 | `SessionService`（改名） | ✅ 同上 |
| Purpur | 26.4 | 13.0.85 | `SessionService` | ✅ 同上 |

编译层面（`tools/build-matrix.py`，同一份源码对四个 API 各编一次）：

| paper-api | 26.1.2 `build.74-stable` | 26.2 `build.135-stable` | 26.3 `build.271-stable` | 26.4 `build.61-alpha` |
| --- | --- | --- | --- | --- |
| 结果 | ✅ 31 class | ✅ 31 class | ✅ 31 class | ✅ 31 class |

其它服务端的现实情况（2026-12 查证）：

- **Arclight**：上游可下载的最新线是 `Dipper` = **26.1.2**；26.3 的源码在 `CelestialSpring` 分支尚未发 jar；26.2 / 26.4 无构建。混合服侧待用 26.1.2 实机验证。
- **Leaves**：最新只到 **1.21.11**，没有 26.x 版本，无法在 26.x 上验证。
- **Paper API 26.4**：目前只有 alpha（无 stable），Purpur 26.4 已可用。

## 开源协议

本项目以 **GNU Affero General Public License v3.0 (AGPL-3.0)** 发布，详见
[LICENSE](./LICENSE)。
