# langchain-blog — LangChain 官方博客爬虫

## 这是什么

爬取 LangChain 官方博客 **https://www.langchain.com/blog** 中 **"Recent stories"** 区块的全部文章：列表元数据（标题/链接/作者/日期/分类/阅读时长）+ 每篇正文（HTML 片段）。增量可重跑，适合每天定时跑一次只补新文章。

## 站点机制（2026-09-30 实测，站点改版时优先复查这里）

- 列表页是 **服务端渲染** 的静态 HTML，不需要无头浏览器，纯 `requests` 即可。
- "Recent stories" 列表容器：`div.blog-list.is-normal`，每页 **16 篇**。
  页面顶部还有个"精选"区（Harrison's In the Loop 等，容器 class 为 `blog-list is-featured`），
  它的文章会出现在每一页上，本爬虫通过只解析 `is-normal` 容器将其排除。
- **翻页机制**：Finsweet 分页，下一页 URL 为查询参数 `?8457a1db_page=N`（N=2,3,…），
  第一页就是裸的 `/blog`。翻到最后一页后，页面不再有 `aria-label="Next Page"` 的链接——这是停止条件。
  注意：请求超过最后一页的页码时，服务端会把内容"夹回"最后一页（不报 404），
  所以脚本还有第二个停止条件：整页都是已见过的条目就停。
- 正文容器：`div.blog-post-content` 内的 `div.w-richtext`。**注意页面里可能有两个 richtext**：
  排在前面的是 "Key takeaways" 摘要框（容器 `div.blog-key-takeaways`），后面才是正文
  （class 含 `text-rich-text-v2-blog-post`）。脚本会排除摘要框、按顺序拼接其余块
  （个别文章正文被拆成多块）。若整个容器缺失，兜底取页面中文本最长的 `div.w-richtext`，
  都找不到时存空 `content.html` 并打警告。
- 全站共 **33 页 / 528 篇**（2026-09-30 数值，随更新增长）。

## 用法

### 环境准备（一次性）

使用 WorkBuddy 托管 Python 3.13.12 的 venv（路径固定）：

```bash
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe -m pip install -i https://pypi.org/simple requests beautifulsoup4
```

> 注意：本机 pip 全局配置的清华镜像路径（`mirrors.tuna.tsinghua.edu.cn/pypi/web/simple`）实测装不上包
> （报 "from versions: none"），必须加 `-i https://pypi.org/simple` 走官方源。

### 运行

```bash
# 全量抓取 / 日常增量更新（无参数即可）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/langchain-blog/crawl_langchain_blog.py

# 小样测试：只抓 5 篇正文（位置参数，不写 flag）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/langchain-blog/crawl_langchain_blog.py 5

# 强制重抓：无视已有 content.html，全部重新抓取（提取逻辑升级后用）
C:/Users/123/.workbuddy/binaries/python/envs/default/Scripts/python.exe G:/Code/blog-research-crawlers/langchain-blog/crawl_langchain_blog.py refresh
```

每次运行做两件事：

1. **翻页抓列表**（33 个请求，约 20 秒），重写 `output/index.json`，统计相比上次新增了哪些文章。
2. **补正文**：按 slug 扫描磁盘，只对还没有 `content.html` 的文章请求详情页，
   存 `meta.json` 和 `content.html` 到所有命中分类目录。多分类每类一份副本。

### 性能预期

- 增量日常跑：约 20 秒（只有列表翻页 + 新增几篇）。
- 首次全量：528 篇 × (请求 + 0.4s 礼貌延时)，约 10 分钟。

## 输出结构（按分类/年/月分层，不平铺）

```
output/
  index.json                                      # 全量元数据索引（列表页顺序 = 时间倒序），每次运行整体重写
  articles/<分类>/<年>/<月>/<slug>/meta.json      # 单篇元数据，字段：slug/url/title/authors/date/categories/read_time_min
  articles/<分类>/<年>/<月>/<slug>/content.html   # 自包含完整 HTML 文档（内嵌基础 CSS，本地双击即可阅读）
```

多分类文章（categories 列表，实测 312 篇多分类）在每个分类目录下各存一份完整副本；无分类进 `_未分类/`，无日期进 `_无日期/`。同一篇只请求一次网络。日期英文（如 `July 22, 2026`）规范化为 ISO 后切年/月。

`content.html` 的正文部分是 `<body>` 里原样保留的 `div.w-richtext` 片段。解析时先选中正文容器，
避免把 `<head>` 里的 CSS 文本混进提取结果：

```python
import json
from pathlib import Path
from bs4 import BeautifulSoup

out = Path(r"G:/Code/blog-research-crawlers/langchain-blog/output")
articles = json.loads((out / "index.json").read_text(encoding="utf-8"))
for a in articles[:3]:
    print(a["date"], a["title"], a["url"])

# 正文按分类/年/月分层，用 rglob 按 slug 找，不必写死分类和日期
html = next((out / "articles").rglob("building-prod-with-jev-and-langgraph/content.html")).read_text(encoding="utf-8")
soup = BeautifulSoup(html, "html.parser")
text = " ".join(rt.get_text(" ", strip=True) for rt in soup.select("div.w-richtext"))
```

## 脚本内可调参数

全部集中在 `crawl_langchain_blog.py` 顶部：`DELAY`（请求间隔，默认 0.4s，别调太小）、
`TIMEOUT`、`RETRIES`、`PAGE_PARAM`（翻页参数名，站点改版时同步改）。
