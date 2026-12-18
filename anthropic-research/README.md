# anthropic-research — Anthropic Research 爬虫

## 这是什么

爬取 **https://www.anthropic.com/research** 页面的全部文章：Featured 精选（含 /news/、/institute/ 栏目）+ 全量 Publications。增量可重跑。

## 关于 "Publications 里没有的文章"（站点分类口径）

/research 页面是**混排**的：

| 区块 | URL 前缀 | 例子 | section 字段 |
|------|----------|------|--------------|
| Featured 精选 | `/news/...`、`/institute/...` | "Claude discovers a novel enzyme system"、'Scenarios for our Economic Future' | `featured` |
| Publications | `/research/...` | "Formalizing Fermat's Last Theorem" | `publication` |

酶发现那篇被 Anthropic 归为 News、经济模型归为 Institute，所以不在 Publications 列表里——但本爬虫**两者都抓**，用 meta 的 `section` 字段区分。

## 站点机制（2026-09-30 实测）

- Next.js 站点，但列表和详情都是服务端渲染，纯 `requests` 即可。
- **首页条目分散在多种 CSS-module 容器**（FeaturedGrid 等），共同特征是 `<a>` 内含 `<time>` 日期；
  少数 featured 条目（如 econ-scenarios）日期渲染在 `<a>` 外，脚本用第二遍扫描
  （含 h2/h3/h4 标题的 /news/、/institute/ 链接）兜底，日期由详情页补齐。
- **全量 Publications 唯一服务端可取的来源是 sitemap.xml**：首页和团队页
  （/research/team/alignment 等）静态 HTML 都只展示最新约 10 条，更老的在 JS load-more 后面。
  sitemap 共 161 个 `/research/` URL（已排除 `/research/team/`）。
- sitemap 条目不带标题/日期，抓详情页时从 `h1` / `<time>` / `meta[property=article:published_time]` 补齐。
- 正文容器：`<article>`（/research/ 与 /news/）；`<main>` 兜底（/institute/ 交互页，如 econ-scenarios 是个可交互的模型浏览器，抓到的是页面 UI 文本）。
- 相对路径图片/链接转绝对地址。

## 用法

```bash
# 全量 / 增量更新（无参数）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/anthropic-research/crawl_anthropic_research.py

# 限制篇数（测试用）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/anthropic-research/crawl_anthropic_research.py 5

# 强制重抓
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/anthropic-research/crawl_anthropic_research.py refresh
```

依赖同其他子爬虫：`requests + beautifulsoup4`（venv 已装好）。

## 输出结构（按分类/年/月分层，不平铺）

```
output/
  index.json                                      # 全量元数据索引（featured 在前，publications 按 sitemap 顺序）
  articles/<分类>/<年>/<月>/<slug>/meta.json      # slug/url/title/date/category/section
  articles/<分类>/<年>/<月>/<slug>/content.html   # 自包含完整 HTML 文档（内嵌基础 CSS）
```

多分类文章（category 逗号分隔）在每个分类目录下各存一份完整副本；无分类进 `_未分类/`，无日期进 `_无日期/`。同一篇只请求一次网络。增量按 slug 扫描磁盘，`refresh` 会清理旧分类副本后再写。

## 已知边界

- 无 category 的文章（2026-12-18 实测 86 篇）：交互式工具页（econ-scenarios、AI-fluency-index 等）
  和部分旧版页面，站点本身就没有分类标签，这些文章进 `_未分类/` 目录；无 date 的仅 2 篇，进 `_无日期/`。
- category 取自详情页 hero 区的 `div[class*=subjects]`，多团队并列时为逗号分隔
  （如 "Interpretability, Research"）。
- Anthropic 更新较频繁（每周多篇），已配每日 09:30 定时任务。
