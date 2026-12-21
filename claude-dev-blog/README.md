# claude-dev-blog — Claude Developer Blog 文章爬虫

抓取 [claude.dev/blog](https://claude.dev/blog) 的全部文章，共 **24 篇**（2026-12-20 实测）。这是 Anthropic 面向开发者的博客（Claude Code / Agent / 工程实践），与 `claude-com-resources/`（`claude.com/resources`）是**两个不同站点**，目录分开。

## 为什么用 `.md` 源抓正文

这是本站点特有的优势：每篇文章都提供官方 Markdown 全文源，例如：

```
https://claude.dev/blog/rethinking-claude-code-best-practices/     # 详情页 HTML
https://claude.dev/blog/rethinking-claude-code-best-practices.md   # 官方 .md 全文
```

`.md` 前 9 行是元数据，第 8 行 `---` 之后是完整正文（含表格、代码块、链接）：

```
# Rethinking Claude Code best practices
（空行）
Our best practices moved from the prompt to your setup. ...
（空行）
- Author: Lydia Hallie (Member of Technical Staff)
- Published: 2026-12-16
- URL: <https://claude.dev/blog/rethinking-claude-code-best-practices/>
（空行）
---
（正文...）
```

用 `.md` 作正文比解析 HTML DOM 更稳定——不需要猜正文容器，也不会混入导航/hero 噪音。脚本用 `markdown` 库把正文转成 HTML，套进自包含模板后存成 `content.html`，与仓库其他五站保持同一输出约定。

## 列表来源：sitemap，不用翻页

- `https://claude.dev/sitemap.xml`，正则只留 `https://claude.dev/blog/<slug>/`，实测 24 篇。
- 每个 `<url>` 带 `<lastmod>`（ISO 日期），作为 date 的第一兜底。
- `/blog` + `/page/2/` + `/page/3/` 翻页虽然也能列出 24 篇，但第 3 页混入了视频卡片，故不用来取清单。

## 元数据来源

字段尽量从 `.md` 头部取，取不到再回退 HTML 详情页（JSON-LD `BlogPosting` + meta 标签）：

| 字段 | 首选来源 | 兜底来源 |
|------|----------|----------|
| `title` | md 首行 `# ` | JSON-LD `headline` → `<h1>` → slug |
| `date` | md `- Published:` | sitemap `<lastmod>` → `meta[article:published_time]` |
| `category` | HTML `#mCat`（如 `Playbooks` / `Engineering` / `Agents`） | JSON-LD `articleSection` |
| `author` | md `- Author:`（去掉括号里职称） | JSON-LD `author.name` |
| `description` | md 第 3 行 | `meta[og:description]` → JSON-LD `description` |
| `reading_time_min` | HTML `#mTime` 里的数字 | —（默认 0） |

该站分类目前是**单值**（实测 Playbooks / Engineering / Agents），但脚本沿用仓库的多分类副本约定：万一分出多值（逗号分隔），每个分类目录各存一份完整副本。

站点响应未声明 charset，requests 默认会解出 `Hereâs` 这种乱码；脚本统一用 `resp.content.decode('utf-8')` 规避。

## 环境与依赖

需要 Python 3 + `requests` / `beautifulsoup4` / `markdown`。仓库根目录 `requirements.txt` 已含前两项，`markdown` 需额外装：

```bash
python -m pip install -r D:/Code/blog-research-crawlers/requirements.txt
python -m pip install markdown
```

## 用法

以下路径都是从本脚本所在目录出发，可直接复制执行：

```bash
# 全量抓取（增量：已存在的正文自动跳过，只补新文章）
python D:/Code/blog-research-crawlers/claude-dev-blog/crawl_claude_dev_blog.py

# 只抓前 5 篇（小样验收）
python D:/Code/blog-research-crawlers/claude-dev-blog/crawl_claude_dev_blog.py 5

# 强制重抓全部（分类变更时清掉旧副本再写）
python D:/Code/blog-research-crawlers/claude-dev-blog/crawl_claude_dev_blog.py refresh
```

不带参数时按 sitemap 顺序逐篇请求，每篇两次网络请求（`.md` + 详情页），间隔 0.4 秒。失败的文章会在末尾单独列出 slug。

## 输出结构

```
output/
  index.json                                    # 全量索引，24 条唯一文章
  articles/<分类>/<年>/<月>/<slug>/meta.json    # 单篇元数据
  articles/<分类>/<年>/<月>/<slug>/content.html # .md 正文转成的自包含 HTML
```

- 多分类文章在每个分类目录下各存一份完整副本；无分类进 `_未分类/`，无日期进 `_无日期/`。
- 同一篇只请求 `.md` + 详情页各一次，落盘时复制到所有分类目录。
- `index.json` 保持每篇唯一一条，不随副本数膨胀。
- 增量重跑按 slug 扫描磁盘，正文已存在即跳过；站点撤下的历史文章靠磁盘 meta 回填进索引。

## 边界与实测情况

- 全量 24 篇（sitemap 权威清单），成功 24、空正文 0、失败 0。
- `reading_time_min` 从 HTML `#mTime` 的数字提取；部分页面该值为空则记 0。
- 站点文风偏工程实践，正文里常引用 `claude.com/resources` 文章，这些外链保持原样不抓取。
- 与其他站一样：改过解析逻辑后要用 `refresh` 重抓，增量模式不会自动覆盖旧正文。
