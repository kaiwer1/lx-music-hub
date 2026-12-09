# lx-music-hub

将 **LX Music 增强服务端（[XCQ0607/lxserver](https://github.com/XCQ0607/lxserver)）** 与 **多平台聚合音源引擎（[CharlesPikachu/musicdl](https://github.com/CharlesPikachu/musicdl)）** 整合到同一个 Docker Compose 项目，通过轻量级 **Nginx 单端口网关** 对外统一提供服务。

**只需要 1 个端口 / 1 条内网穿透隧道**，即可同时满足：
- 外网访问 **落雪 Web 播放器**（`/`）与 **后台管理**（`/admin`）
- 手机 / 电脑客户端 **多端歌单同步**（WebSocket + HTTP）
- Subsonic 客户端接入（`/rest`）
- 手机原版落雪 App **在线导入自建聚合音源**（`/musicdl/s/<API_KEY>/musicdl-lx-source.js`）
- 网页播放器 **容器内网零延迟直连** 自建音源（`http://musicdl-api:9528/...?internal=1`）

---

## 架构概览

```text
手机落雪 App / 浏览器 / 音流等客户端（只需 1 个端口 / 1 条隧道）
                     │
                     ▼
        [gateway: nginx] (:9528)
         ├── / , /admin , /rest , 同步协议 ──► [lxserver] (:9527)
         └── /musicdl/*                   ──► [musicdl-api] (:9528)
                                                   ▲
                    lxserver 网页端容器内网直连 ───┘ (http://musicdl-api:9528)
```

---

## 目录结构

```text
lx-music-hub/
├── docker-compose.yml              # 正式版（使用 GitHub Actions 自动构建的 GHCR 镜像）
├── docker-compose.zero-build.yml   # 免编译直拉版（适合绿联 UGOS 面板或本地直接启动）
├── .env.example                    # 环境变量配置模板（复制为 .env 使用）
├── gateway/
│   └── nginx.conf                  # 单端口统一路由（支持 WebSocket 同步与 SSE 流）
├── musicdl-api/                    # 自建音源后端源码（支持并发竞速、副标题清洗、灰歌换源）
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── run.py
│   ├── musicdl-lx-source.js
│   └── app/
└── .github/workflows/
    └── docker-publish.yml          # GitHub Actions 自动构建多架构 Docker 镜像并推送到 GHCR
```

---

## 快速部署

### 第一步：准备配置文件
复制模板文件并修改关键配置（**切勿将 `.env` 提交到公开仓库**）：

```bash
cp .env.example .env
```

重点修改 `.env` 中的这几项：
- `GATEWAY_PORT=9528`：统一对外端口
- `API_KEY=...`：改成 20 位以上随机字母数字强密码
- `PUBLIC_BASE_URL=...`：如果你的外网地址固定（例如 `http://frp-xxx.com:12345/musicdl`），填上它；留空则自动按请求头推断
- 如果你要保留原有 `lxserver` 的数据（例如绿联 NAS 上的 `/volume1/音乐/`），修改：
  ```env
  LX_DATA_DIR=/volume1/音乐/data
  LX_CACHE_DIR=/volume1/音乐/cache
  LX_MUSIC_DIR=/volume1/音乐/music
  ```
  > 迁移旧数据时，记得先停掉旧的单独 `lx-sync-server` 容器，避免两个容器同时占用同一端口或写入同一份 SQLite 数据库。

---

### 第二步：启动服务

#### 方式 A：使用 GHCR 镜像（推荐，秒级启动）
> 首次使用前，请在 GitHub 仓库的 **Actions** 页面运行一次构建，并在 GitHub Packages 中将 `lx-music-hub-api` 设为 `Public`（若为 Private 需先在 NAS 上 `docker login ghcr.io`）。

```bash
docker compose up -d
```

#### 方式 B：绿联 UGOS / 免编译直拉版
```bash
docker compose -f docker-compose.zero-build.yml up -d
```

---

## 入口与音源导入地址

假设你的外网或局域网统一入口为 `http://你的地址:9528`：

| 用途 | 地址 |
|---|---|
| 落雪 Web 播放器 | `http://你的地址:9528/` |
| 落雪同步管理后台 | `http://你的地址:9528/admin` |
| **自主音源控制台（体检/换源/修复）** | `http://你的地址:9528/musicdl/admin` |
| 落雪手机/桌面端数据同步地址 | `http://你的地址:9528` |
| 音源健康检查 | `http://你的地址:9528/musicdl/health` |
| **手机原版落雪 App 在线导入** | `http://你的地址:9528/musicdl/s/你的API_KEY/musicdl-lx-source.js` |
| **`lxserver` 网页端内网直连导入** | `http://musicdl-api:9528/s/你的API_KEY/musicdl-lx-source.js?internal=1` |

> `lxserver` 网页端使用 `?internal=1` 地址后，网页播放器请求音频解析时直接走 Docker 内部网络，**不绕公网隧道**，速度更快、更稳定。

---

## 自主音源管理（不依赖上游更新）

打开 **`http://你的地址:9528/musicdl/admin`**，输入 `.env` 中的 `API_KEY` 即可进入控制台：

1. **三层自主可控管线（按优先级从高到低）**：
   - **单曲永久修复 & 本地接管**：针对歌单里常失效的心头好单曲，可在后台绑定「固定直链 URL」「自定义搜索词」或直接上传 FLAC/MP3 到 NAS，从此永不失效。
   - **NAS 本地曲库自动匹配**：自动扫描挂载的 `LX_MUSIC_DIR`（`/local-music`），同名曲目毫秒级直出本地无损。
   - **自有平台插件（`musicdl-api/app/providers/`）**：独立维护 `kuwo.py`、`migu.py` 等几十行小文件，某个平台接口失效时自己改这一文件推送即可自动编译生效；还可在后台通过 **「自定义 HTTP 源」** 零代码接入任意第三方解析接口。
   - **`musicdl` 并发兜底（可一键关闭）**：保留在末位作为兜底，不想用随时可在后台取消勾选 `musicdl_fallback`。
2. **一键源体检 & 实时解析日志**：在后台可一键测活所有内置与自定义源，并查看最近 50 条真实解析耗时、命中源和报错原因。

---

## 升级与维护

- **自动更新 `musicdl` 镜像**：本仓库的 GitHub Actions 每周一会自动重新构建并推送最新的 `ghcr.io/kaiwer1/lx-music-hub-api:latest`（也可随时在 GitHub Actions 页面点击 **Run workflow** 手动触发）。之后在 NAS 上拉取新镜像重启即可：
  ```bash
  docker compose pull musicdl-api && docker compose up -d
  ```
- **免编译版更新 `musicdl`**：在 `.env` 中临时将 `UPGRADE_MUSICDL=true` 重启一次，待日志提示 `Application startup complete.` 后改回 `false`。

---

## 鸣谢与声明

- 数据同步与 Web 播放器服务端：[XCQ0607/lxserver](https://github.com/XCQ0607/lxserver)
- 多平台音源解析引擎：[CharlesPikachu/musicdl](https://github.com/CharlesPikachu/musicdl)
- 本项目仅用于个人学习与私有曲库技术研究，请遵守各音乐平台版权协议与相关法律法规。
