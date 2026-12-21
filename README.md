# blog-research-crawlers — AI 机构博客/研究内容爬虫合集

## 这是什么

一组"一个站点一个目录"的爬虫集合，覆盖各 AI 机构/公司的 **blog 与 research/publications** 页面。每个子目录是一个**完全自包含**的站点专用爬虫：自己的脚本、自己的 README、自己的输出数据，互不依赖、互不影响。

## 为什么按站点分目录，而不是写一个通用爬虫

不同博客的技术栈差异极大，列表选择器、翻页机制、正文容器全都不一样。例如：

| 站点 | 技术栈 | 翻页方式 | 正文容器 |
|------|--------|----------|----------|
| LangChain 博客 | Webflow + Finsweet | 查询参数 `?8457a1db_page=N` | `div.blog-post-content div.w-richtext` |
| Lilian Weng 博客 | GitHub Pages / Jekyll | 无分页，单页长列表 | Jekyll 生成的 `article` 正文 |
| Anthropic Research | 自研站（CSS modules） | 无翻页，列表 = 首页 + sitemap.xml | 首页 `<a><time>` 条目 + 详情页正文 |
| Claude Resources | Next.js + CSS modules | 列表 = sitemap.xml（英文 articles 323 篇）；分区页有 `?page=N` | 详情页 `article .w-richtext`，元数据在侧栏 label/value |
| Claude Dev Blog | 自建站 | 列表 = sitemap.xml（24 篇，带 lastmod）；列表页 `/page/N/` 混视频故不用 | 每篇有官方 `.md` 全文源 `blog/<slug>.md`，元数据在 JSON-LD |
| 苏剑林博客 (spaces.ac.cn) | 自建站 | 403 cookie 挑战 + 分类目录页 `/category/<slug>/<N>/` | `div.PostContent`（含 MathJax 公式） |
| felixrieseberg.com | Ghost 6.71 | 无翻页，列表 = sitemap-posts.xml（42 篇） | `div.gh-content` |
| OpenAI / Meta AI / MSR 等 | 各不相同（部分有反爬，见各子目录 README） | 待逐站探明 | 待逐站探明 |

做"通用框架 + 站点配置"只会引入不必要的抽象层。每个站复制一份脚本、改掉选择器和翻页逻辑即可，某个站改版也只动自己那份。

## 目录结构

```
G:/Code/blog-research-crawlers/
  README.md                        # 本文件：总说明
  langchain-blog/                  # LangChain 官方博客（www.langchain.com/blog）
    crawl_langchain_blog.py        # 爬虫脚本（含详细用法注释）
    README.md                      # 该站点的机制说明与用法
    output/                        # 抓取结果
  lilianweng-posts/                # Lilian Weng 博客（lilianweng.github.io）
    crawl_lilianweng_posts.py      # 爬虫脚本（archives 页一次取全列表，无分页）
    README.md                      # 该站点的机制说明与用法
    output/
  anthropic-research/              # Anthropic Research（www.anthropic.com/research）
    crawl_anthropic_research.py    # 爬虫脚本（首页 featured + sitemap 全量 publications）
    README.md                      # 该站点的机制说明与用法（含 featured/publication 分类口径）
    output/
  claude-com-resources/            # Claude Resources（claude.com/resources，只抓英文 articles）
    crawl_claude_com_resources.py  # 爬虫脚本（sitemap 全量清单 + 详情页侧栏补分类）
    README.md                      # 该站点的机制说明与用法（含日期规范化说明）
    output/                        # articles/<分类>/<年>/<月>/<slug>/
  claude-dev-blog/                 # Claude Dev Blog（claude.dev/blog，24 篇）
    crawl_claude_dev_blog.py       # 爬虫脚本（sitemap 全量清单 + 官方 .md 源转正文）
    README.md                      # 该站点的机制说明与用法（含 .md 源与 JSON-LD 元数据）
    output/                        # articles/<分类>/<年>/<月>/<slug>/
  sujianlin-blog/                  # 苏剑林科学空间（spaces.ac.cn），按中文分类目录存储
    crawl_sujianlin_blog.py        # 爬虫脚本（10 个分类目录页翻页 + 403 cookie 挑战重试）
    README.md                      # 该站点的机制说明与用法（含分类映射与 MathJax 处理）
    output/                        # articles/<中文分类>/<年>/<月>/<slug>/
  felixrieseberg-blog/             # Felix Rieseberg 博客（felixrieseberg.com，Electron/Claude）
    crawl_felixrieseberg_blog.py   # 爬虫脚本（sitemap-posts.xml 取全列表，无翻页）
    README.md                      # 该站点的机制说明与用法
    output/
```

## 统一的输出约定（各子项目保持一致）

每个子爬虫的 `output/` 都是 `index.json` + `articles/` 两级，但 `articles/` 下按站点元数据分层，不再全部平铺：

```
output/
  index.json                       # 全量元数据索引，每篇唯一一条（不随副本数膨胀）
  articles/.../<slug>/meta.json    # 单篇元数据（标题/URL/作者/日期/分类等）
  articles/.../<slug>/content.html # 自包含 HTML 文档（内嵌基础 CSS，本地双击可读）
```

`articles/` 到 `<slug>` 之间的层级由各站已有的单值元数据决定：

| 站点 | 分层 | 多分类处理 |
|------|------|-----------|
| anthropic-research / langchain-blog / claude-com-resources / claude-dev-blog | `<分类>/<年>/<月>/<slug>/` | 每个分类各存一份完整副本 |
| sujianlin-blog | `<中文分类>/<年>/<月>/<slug>/` | 每个命中分类各一份副本 |
| lilianweng-posts / felixrieseberg-blog | `<年>/<月>/<slug>/`（无分类字段） | — |

- 多分类文章只请求一次网络，落盘时复制到所有分类目录；无分类进 `_未分类/`，无日期进 `_无日期/`。
- 同一 slug 的所有副本元数据与正文完全一致；`index.json` 保持每篇唯一一条。
- 所有爬虫都是**增量可重跑**：按 slug 扫描磁盘，正文已存在的文章自动跳过；`refresh` 会先清理旧副本再按当前分类写入。

## 如何新增一个站点的爬虫

1. 在本目录下新建子目录，如 `some-blog/`。
2. 复制任一现有脚本为起点，改三处：列表 URL 与翻页逻辑、列表条目解析（元数据字段）、正文容器选择器。
3. 先探明站点机制再动手：`curl -s <列表页> -A "Mozilla/5.0" -o page.html` 后用浏览器/grep 检查
   - 列表是不是服务端渲染（静态 HTML 里有没有文章条目）；
   - 翻页是 URL 参数还是 JS 加载（搜索 `pagination`、`Next`、`page=`）；
   - 正文在哪个容器（搜 `richtext`、`article`、`post-content` 等）。
4. 写好脚本后先 `python xxx.py 5`（限制篇数）小样验证，再全量跑。
5. 补一份子目录 README（机制、依赖、用法），与本文件的风格一致。
