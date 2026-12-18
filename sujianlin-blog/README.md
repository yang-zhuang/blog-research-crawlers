# sujianlin-blog — 苏剑林博客（科学空间）爬虫

## 这是什么

爬取苏剑林的博客 **https://spaces.ac.cn/**（科学空间）的全部文章，**按站点自身的 10 个一级分类分目录存储，不平铺**。元数据（标题/日期/分类）+ 每篇正文（自包含 HTML 文档）。增量可重跑。

## 站点机制（2026-10-11 实测，站点改版时优先复查这里）

- WordPress 自建主题，服务端渲染，纯 `requests` 即可，无需无头浏览器。
- **反爬**：首次请求返回 **403**，响应头种两个 Cookie 并返回一个 `window.location.href` 自跳转页；
  同一会话（Cookie 已留存）原样重试即 200。脚本用 `requests.Session` + 403 重试实现。
- **没有 sitemap**（404）。全量清单靠逐分类翻页：`/category/<Slug>/<页码>/`
  （第 1 页不带页码），每页 8 篇（`div.PostHead`：`h2>a` 标题 +
  `span.submitted` 作者/日期/阅读数），翻到空页为止。
- **文章页不标注自己的分类**（侧栏分类列表无 current-cat 高亮），归属靠逐分类列表反查。
  一篇文章可属多个分类（AI 文章常同时挂 信息时代 + 数学研究）；
  **主分类 = 固定遍历顺序（站点侧栏顺序）中第一个命中的分类**，
  全部分类记录在 meta 的 `categories` 字段。
- 正文容器：`div.Post > div.PostContent`；标题取详情页 `h1`（比列表页更完整）。
- **数学公式**：原站用 MathJax 2.7.9 在浏览器端渲染，正文 HTML 里存的是裸 LaTeX
  （`$...$` 行内、`\begin{equation}` 等）。`content.html` 模板内嵌 **MathJax 3.2.2**
  （jsdelivr CDN，`tags: 'ams'` 自动编号），打开即渲染，效果对齐原站；
  需要联网加载渲染器，离线打开公式退回裸 LaTeX。
- 文章 URL 形如 `/archives/<数字ID>`，slug 即数字 ID。
- 各分类规模见 `output/articles/README.md`（全站去重 1341 篇）。

## 用法

```bash
# 全量 / 增量更新（无参数）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/sujianlin-blog/crawl_sujianlin_blog.py

# 限制篇数（测试用）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/sujianlin-blog/crawl_sujianlin_blog.py 5

# 强制重抓
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/sujianlin-blog/crawl_sujianlin_blog.py refresh
```

依赖同其他子爬虫：`requests + beautifulsoup4`（venv 已装好）。

## 性能预期

- 列表翻页：10 个分类共约 180 个列表请求，约 3-5 分钟（含反爬重试开销）。
- 首次全量正文：1341 篇 × (请求 + 0.4s 延时)，约 30-40 分钟。
- 增量日常跑：列表翻页 + 新增几篇，约 5 分钟。

## 输出结构（按分类/年/月分层，不平铺）

```
output/
  index.json                                            # 全量元数据索引：slug/url/title/date/primary_category/categories
  articles/README.md                                    # 分类说明表（信息时代 = AI/NLP 主阵地等，一眼可查）
  articles/<中文分类>/<年>/<月>/<文章ID>/meta.json      # slug/url/title/date/primary_category/categories
  articles/<中文分类>/<年>/<月>/<文章ID>/content.html   # 自包含完整 HTML 文档（内嵌基础 CSS）
```

- 在原有 10 个一级分类下插入 `年/月` 两级；多分类文章（实测 106 篇）在每个命中分类目录下各存一份完整副本；无日期进 `_无日期/`。同一篇只请求一次网络。
- 文章 ID 即站点 `/archives/<ID>` 的数字。
- "生活/情感" 分类目录名写作 `生活情感`（斜杠不能做目录名）。
- 解析正文：`content.html` 的 `<body>` 里是原样保留的 `div.PostContent`，
  先选容器再取文本，与其他子爬虫一致。
