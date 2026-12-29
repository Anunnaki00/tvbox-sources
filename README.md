# TVBox 自动源列表（Anunnaki00/tvbox-sources）

一份可直接订阅给 **TVBox / 影视仓** 的配置 JSON。GitHub Actions 每天定时把社区采集站逐个实测（真能搜到结果才保留），合并直播 m3u，自动重建并提交回本仓库。

## 订阅地址

在 TVBox / 影视仓里：**设置 → 配置地址（或数据源订阅）**，粘贴下面任一地址：

```
https://cdn.jsdelivr.net/gh/Anunnaki00/tvbox-sources@main/config.json
```

raw 备用：

```
https://raw.githubusercontent.com/Anunnaki00/tvbox-sources/main/config.json
```

## 配置结构（TVBox / CatVod 约定）

- `sites`：点播站点，**`type: 1` = CMS 直连**，`api` 为苹果 CMS `provide/vod` 接口，不需要 jar；`searchable / quickSearch / filterable` 均为 1。
- `lives`：直播源，**`type: 0`**，`url` 为 m3u / m3u8 播放列表，`epg` 为节目单地址。
- `parses / flags / rules / ads`：默认留空，按需自行补充。

> 说明：`type: 3` 是需要客户端 Spider 引擎的 jar / 爬虫源（`csp_*` / `.js` / `.jar`），本仓库不产出这类条目。

## 常用调整（在 `.github/workflows/update-sources.yml` 或 `build_tvbox.py` 顶部）

| 项 | 作用 | 默认 |
|:--|:--|:--|
| `FILTER_ADULT` | `1` 直接剔除成人源；`0` 保留并标记 | `1` |
| `LIVE_EPG` | 直播节目单 XMLTV 地址 | `http://epg.51zmt.top:8000/e.xml` |
| `SKIP_LIVE` | `1` 不输出直播源 | `0` |
| `PROBE_TIMEOUT` | 单个站点探测超时（秒） | `12` |
| `PROBE_WORKERS` | 实测并发数 | `16` |
| `CATALOGS` / `FALLBACK` | 候选点播站目录与兜底站 | 见脚本顶部 |

## 常见问题

- **订阅后站点空白 / 打不开**：先确认仓库是 **Public**（私有仓库 raw 匿名访问会 404）；两个地址换着用（jsDelivr 优先，raw 备用）。
- **站点能进但搜不到片**：该站接口被限流，等下次自动重建或在 Actions 手动重跑一次；也可在客户端内对该站点单独测活后取消勾选。
- **定时任务延迟**：GitHub 定时触发偶尔延后，想立即刷新就到 **Actions → update-sources → Run workflow**。

## 免责

本仓库仅自动汇总公开的第三方采集接口，片源与直播频道均由第三方提供，可用性、内容合规性与版权责任归原站点所有；请勿用于任何商业用途。
