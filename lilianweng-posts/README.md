# lilianweng-posts — Lilian Weng 博客爬虫

## 这是什么

爬取 Lilian Weng 的博客 **https://lilianweng.github.io/** 的全部文章：列表元数据（标题/链接/日期/阅读时长/作者）+ 每篇正文（自包含 HTML 文档）。增量可重跑。

## 站点机制（2026-09-30 实测）

- 静态站（Hugo），纯 `requests` 即可，无需无头浏览器。
- **列表来源是 `/archives/` 一页**（注意必须带尾部斜杠，不带会 301），一次列出全部文章
  （2026-09-30 时共 52 篇），无列表分页。每条目是 `div.archive-entry`：
  标题 `h3.archive-entry-title`，元信息 `div.archive-meta`
  （格式 `Date: July 4, 2026 | Estimated Reading Time: 31 min | Author: Lilian Weng`）。
- 正文容器：`div.post-content`；文章页里图片是**相对路径**（如 `agent-overview.png`，
  实际位于文章 URL 目录下），脚本用 `urljoin` 统一转为绝对地址。
- 文章URL 形如 `/posts/2023-06-23-agent/`，slug 即目录名（含日期前缀）。
- 该站更新频率低（约每月~每季度一篇），日常增量只需 1 次列表请求 + 少量新文章。

## 用法

```bash
# 全量 / 增量更新（无参数）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/lilianweng-posts/crawl_lilianweng_posts.py

# 限制篇数（测试用）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/lilianweng-posts/crawl_lilianweng_posts.py 5

# 强制重抓
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/lilianweng-posts/crawl_lilianweng_posts.py refresh
```

依赖与 langchain-blog 相同：`requests + beautifulsoup4`（venv 已装好）。

## 输出结构（按年/月分层，不平铺）

```
output/
  index.json                                # 全量元数据索引（archives 顺序 = 时间倒序）
  articles/<年>/<月>/<slug>/meta.json       # slug/url/title/date/read_time_min/author
  articles/<年>/<月>/<slug>/content.html    # 自包含完整 HTML 文档（内嵌基础 CSS，图片为绝对地址）
```

本站无分类字段，故按 `年/月` 分层；英文日期（如 `July 4, 2026`）规范化为 ISO 后切年/月，无日期进 `_无日期/`。

解析注意：CSS 在 `<head><style>`，正文是 `<body>` 里的 `div.post-content`，
先选容器再取文本即可，与 langchain-blog 的解析方式一致。
