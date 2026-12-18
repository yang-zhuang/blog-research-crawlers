# felixrieseberg-blog — felixrieseberg.com 博客爬虫

## 这是什么

爬取 Felix Rieseberg 的个人博客 **https://felixrieseberg.com/** 的全部文章：每篇元数据（标题/链接/日期/阅读时长/主题标签）+ 正文（自包含 HTML 文档）。增量可重跑。

Felix Rieseberg 是 Electron 核心维护者、现 Anthropic 员工（Claude 团队），博客内容以 Electron / Node.js / Windows 开发长文为主，2026 年起新增 AI/Claude 主题文章。

## 站点机制（2026-10-16 实测）

- **Ghost 6.71 博客**，全站服务端渲染，纯 `requests` + UA 即 HTTP 200，
  无 403 挑战、无 JS 动态加载、无分页——五个站点里最省事的一个。
- **全站文章索引 = Ghost 标准 sitemap**：`https://felixrieseberg.com/sitemap-posts.xml`
  一页列全所有文章 URL（2026-10-16 时共 42 篇），无需翻页逻辑。
- 文章页结构**全站统一**（2012 年的老文章也是同一主题，已抽查确认）：
  - 元数据在 `<header class="phead">`：标题 `h1`、日期 `time[datetime]`、
    主题 `span.bm-tag`、阅读时长 `dd.rtm`
  - 正文容器：`<div class="content gh-content">`（Ghost 标准容器）
- 页眉 eyebrow 与 meta 区会重复出现同一主题标签，脚本已按出现顺序去重。
- 老文章（Electron 系列）有大量 `<pre>` 代码块（全站共 93 个），内嵌 CSS 已覆盖样式。
- 该站**无数学公式**（未用 MathJax/KaTeX），故模板不嵌公式渲染脚本。
- 2026-10-16 全量实测：42/42 成功、0 失败；仅出现过 1 次 SSL 瞬断，重试机制自动恢复。

## 用法

```bash
# 全量 / 增量更新（无参数）
C:/Python314/python.exe G:/Code/blog-research-crawlers/felixrieseberg-blog/crawl_felixrieseberg_blog.py

# 限制篇数（测试用）
C:/Python314/python.exe G:/Code/blog-research-crawlers/felixrieseberg-blog/crawl_felixrieseberg_blog.py 5

# 强制重抓
C:/Python314/python.exe G:/Code/blog-research-crawlers/felixrieseberg-blog/crawl_felixrieseberg_blog.py refresh
```

依赖：`requests + beautifulsoup4`（`C:/Python314` 已装好）。

## 输出结构（按年/月分层，不平铺）

```
output/
  index.json                                # 全量元数据索引（按日期倒序）
  articles/<年>/<月>/<slug>/meta.json       # slug/url/title/date/read_time_min/tags
  articles/<年>/<月>/<slug>/content.html    # 自包含完整 HTML 文档（内嵌基础 CSS，图片为绝对地址）
```

- 文章无分类体系（仅松散 tag），故按 `年/月` 分层，不建分类目录；45 个 tag 建目录会碎，tag 仍留在 meta 里。无日期进 `_无日期/`。
- `content.html` 是完整 HTML 文档：`<body>` 内保留 `div.gh-content` 原始片段结构，
  可直接用 BeautifulSoup 解析；双击本地可读。
- 图片统一绝对地址（站内图在 `storage.ghost.io` CDN）。

## 脚本自检记录（2026-10-16）

- 小样 3 篇 → 全量 42 篇，全部成功；
- 审计：42 目录齐全、无 <2KB 异常文件、93 个 `<pre>` 代码块保留、
  42/42 有日期（2012–2026）、tags 无重复。
