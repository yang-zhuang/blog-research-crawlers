# claude-com-resources — Claude Resources 文章爬虫（claude.com）

爬的是 `claude.com`，不是 `claude.dev/blog`（后者是另一个开发者博客，见仓库根 README）。目录名带 `com` 就是为了和将来的 `claude-dev-blog/` 区分。

## 这是什么

爬取 **https://claude.com/resources** 里的英文文章（`https://claude.com/resources/articles/<slug>`）。2026-12-18 实测 sitemap 中共 **323 篇**，增量可重跑。

本目录只抓 articles。guides、webinars、多语言版本、视频页都不抓，原因见下面的"边界"。

## 站点机制（2026-12-18 实测）

| 环节 | 实际情况 | 脚本怎么做的 |
|------|----------|--------------|
| 全量清单 | `https://claude.com/sitemap.xml` 共 5669 条 loc，其中英文 `/resources/articles/<slug>` 323 条 | 正则筛出英文文章 URL，按 slug 去重 |
| sitemap 元数据 | 只有 URL，没有 `<lastmod>`、标题、日期 | 抓详情页补齐所有字段 |
| RSS | `/resources/articles/rss.xml` 只有 49 条，`<link>` 为空，缺最新文章 | **不用**它做清单 |
| 分区列表页 | 五个分区有服务端渲染的 `?page=N` 分页，page1 与 page2 基本不重叠 | sitemap 已覆盖全量，不爬列表页 |
| 日期 | 详情页 `meta[article:published_time]` + JSON-LD `datePublished`，页面无 `<time>` 标签 | 取 meta，做合法性校验，失败回退侧栏 `Date` 显示日期 |
| 分类/产品/作者 | 侧栏是 `<li class="DetailSidebar-...-item">`，里面成对放 `label` 和 `value`；value 可能是链接（多分类用逗号连接） | 按 label 文本读 `Category` / `Product` / `Author` |
| 正文 | `<article>` 内唯一 `.w-richtext` 节点（实测 15/15 命中） | 优先取它，没有再退回 `<article>`、`<main>` |

## 依赖

`requests` + `beautifulsoup4`，与仓库其他爬虫共用一份依赖清单：

```bash
C:/Users/18372/.workbuddy/binaries/python/versions/3.13.12/python.exe -m pip install -r D:/Code/blog-research-crawlers/requirements.txt
```

## 用法

以下命令均在本机实测可原样复制执行：

```bash
# 全量抓取 / 增量更新（只补没有正文的文章）
C:/Users/18372/.workbuddy/binaries/python/versions/3.13.12/python.exe D:/Code/blog-research-crawlers/claude-com-resources/crawl_claude_com_resources.py

# 限制篇数（小样验证）
C:/Users/18372/.workbuddy/binaries/python/versions/3.13.12/python.exe D:/Code/blog-research-crawlers/claude-com-resources/crawl_claude_com_resources.py 5

# 强制重抓（改过字段解析后用它刷新已有文章）
C:/Users/18372/.workbuddy/binaries/python/versions/3.13.12/python.exe D:/Code/blog-research-crawlers/claude-com-resources/crawl_claude_com_resources.py refresh
```

不带参数时按 sitemap 顺序逐篇请求，单篇间隔 0.4 秒；按 slug 扫描磁盘，已有 `content.html` 的文章自动跳过（不依赖目录路径，因为分类是抓完详情页才知道的）。`refresh` 会先清理该 slug 的旧副本再按当前分类写入。失败的文章会在末尾单独列出 slug。

## 输出结构

按"分类 → 年 → 月 → 文章"分层，**多分类文章在每个分类目录下各存一份完整副本**（同一篇只请求一次网络，落盘时复制）：

```
output/
  index.json                                          # 全量索引，323 条唯一文章
  articles/
    Product updates/2026/08/<slug>/meta.json          # 单篇元数据
    Product updates/2026/08/<slug>/content.html       # 单篇正文，内嵌基础 CSS
    Best practices/2026/08/<slug>/                    # 同一篇的另一个分类副本
    _未分类/2026/11/<slug>/                           # 无分类文章
    ...
```

实测 323 篇文章 → 362 份副本（33 篇多分类各多一份）。无日期的文章进 `_无日期/`。注意 `index.json` 只按 slug 计 323 条，不随副本数膨胀。

`meta.json` 字段：

| 字段 | 含义 |
|------|------|
| `slug` | URL 末段，唯一标识；目录名也用它 |
| `url` | 详情页完整地址 |
| `title` | 标题，取 JSON-LD `headline`，退回 `<h1>` |
| `date` | 发布日期，规范化为 `YYYY-MM-DD` |
| `category` | 分区名，如 `Product updates` / `Best practices` / `Perspectives`，可多值逗号分隔 |
| `product` | 侧栏 `Product` 值，可多值 |
| `author` | 侧栏 `Author` 值，没有则为空 |
| `description` | 简介，取 `og:description` 或 JSON-LD `description` |

## 已知边界

- **日期格式**：详情页的 `published_time` 是 `YYYY-MM-DD`，侧栏 `Date` 是 `October 15, 2026` 这类长格式；脚本统一规范化成 `YYYY-MM-DD`。若 meta 日期非法会回退到侧栏显示日期。
- **分类缺失**：不是每篇都有 `Category`（如 `introducing-claude-ship`），缺失时留空，不猜。
- **站点撤文**：sitemap 里已不存在但磁盘上还在的文章，会从 `meta.json` 回填 `index.json`，不会丢历史。请求 404 的文章进失败清单。
- **不抓 guides**：18 篇 guides 详情页没有 `<article>`，也没有 `published_time`，内容是报告落地页；要抓需要单独处理 PDF/交互内容。
- **不抓 webinars**：134 篇是活动页，正文只有几百字符，日期是活动日期而非发布日期。
- **不抓多语言**：`/de/`、`/fr/`、`/ja/` 等是英文版本的翻译副本，且 slug 与英文版重复。
- **改过解析逻辑后要 `refresh`**：增量模式只按 slug 是否已有 `content.html` 判断，旧正文不会自动重写；`refresh` 会清理旧目录副本后再写。
- **分类变更会移目录**：文章分类若被站点改动，`refresh` 会把旧分类目录里的副本删掉、写到新分类目录；普通增量不会做这件事。
