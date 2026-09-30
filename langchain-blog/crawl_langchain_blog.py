# -*- coding: utf-8 -*-
"""
LangChain 官方博客爬虫（https://www.langchain.com/blog 的 Recent stories 区块）

功能：
1. 翻页抓取 "Recent stories" 列表（每页 16 篇，翻页参数 ?8457a1db_page=N），
   提取每篇的元数据：标题 / 链接 / 作者 / 日期 / 分类 / 阅读时长。
2. 逐篇抓取文章详情页，提取正文（div.blog-post-content 下的 div.w-richtext）。
3. 增量可重跑：正文已存在的文章自动跳过，每次运行只补新文章。

输出目录结构（相对本脚本所在目录）：
  output/
    index.json                  # 全量元数据索引（每次运行整体重写）
    articles/<slug>/meta.json   # 单篇元数据
    articles/<slug>/content.html# 单篇正文 HTML 片段（后续可直接解析）

用法：
  全量抓取:     python crawl_langchain_blog.py
  限制本次抓取正文篇数（测试用，位置参数）: python crawl_langchain_blog.py 5

运行环境：requests + beautifulsoup4（安装见 README.md）
"""

import json
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# ---------- 配置（全部集中在这里，按需修改） ----------
LIST_URL = "https://www.langchain.com/blog"
PAGE_PARAM = "8457a1db_page"  # Finsweet 分页参数名，实测有效
BASE_SITE = "https://www.langchain.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
DELAY = 0.4       # 每次请求间隔（秒），别调太小，礼貌抓取
TIMEOUT = 30      # 单请求超时（秒）
RETRIES = 3       # 单请求失败重试次数

SCRIPT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = SCRIPT_DIR / "output"
ARTICLES_DIR = OUTPUT_DIR / "articles"
INDEX_PATH = OUTPUT_DIR / "index.json"

# content.html 存成自包含完整文档（内嵌基础样式），本地双击即可阅读；
# 解析不受影响：正文 w-richtext div 原样保留在 <body> 里，选择器照用。
STANDALONE_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
 body { max-width: 800px; margin: 40px auto; padding: 0 16px; font: 16px/1.7 -apple-system, "Segoe UI", sans-serif; color: #222; }
 img { max-width: 100%; height: auto; }
 table { border-collapse: collapse; width: 100%; margin: 16px 0; }
 th, td { border: 1px solid #999; padding: 6px 10px; text-align: left; vertical-align: top; }
 th { background: #f2f2f2; }
 pre { background: #f6f8fa; padding: 12px; overflow-x: auto; border-radius: 6px; }
 code { font-family: Consolas, monospace; background: #f0f0f0; padding: 1px 4px; border-radius: 3px; }
 pre code { background: none; padding: 0; }
 h1, h2, h3 { line-height: 1.3; }
 blockquote { border-left: 4px solid #ccc; margin: 0; padding-left: 16px; color: #555; }
</style>
</head>
<body>
__CONTENT__
</body>
</html>
"""


def http_get(url):
    """带重试的 GET，返回 text；彻底失败抛异常。"""
    last_err = None
    for attempt in range(1, RETRIES + 1):
        try:
            resp = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
            resp.raise_for_status()
            return resp.text
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"    [warn] 第 {attempt}/{RETRIES} 次请求失败: {url} -> {e}")
            time.sleep(DELAY * attempt)
    raise RuntimeError(f"请求彻底失败: {url} -> {last_err}")


def parse_list_page(html):
    """解析一页列表 HTML，返回 (articles, has_next)。

    只取 div.blog-list.is-normal 容器（即 Recent stories 区块），
    顶部精选区（blog-list is-featured）会被自动排除。
    """
    soup = BeautifulSoup(html, "html.parser")
    articles = []
    for item in soup.select("div.blog-list.is-normal div.blog-item.w-dyn-item"):
        a = item.select_one("a.blog-link-absolute")
        if not a or not a.get("href"):
            continue
        slug = a["href"].rstrip("/").split("/")[-1]
        title_el = item.select_one('h2[fs-list-field="title"]')
        authors = [el.get_text(" ", strip=True)
                   for el in item.select(".blog-author-name-item")]
        categories = [el.get_text(" ", strip=True)
                      for el in item.select(".blog-categories-label")]
        date_el = item.select_one(".date-color")
        read_el = item.select_one(".read-time-wrapper")
        articles.append({
            "slug": slug,
            "url": BASE_SITE + a["href"],
            "title": title_el.get_text(" ", strip=True) if title_el else "",
            "authors": authors,
            "date": date_el.get_text(" ", strip=True) if date_el else "",
            "categories": categories,
            "read_time_min": read_el.get_text(" ", strip=True).replace("min", "").strip() if read_el else "",
        })
    # 去重（同页理论上不重复，防御一下）
    seen, unique = set(), []
    for art in articles:
        if art["slug"] not in seen:
            seen.add(art["slug"])
            unique.append(art)
    has_next = soup.select_one('a[aria-label="Next Page"]') is not None
    return unique, has_next


def crawl_listing():
    """翻页抓完整个 Recent stories 列表，返回按出现顺序排列的文章元数据列表。"""
    all_articles, seen = [], set()
    page = 1
    while True:
        url = LIST_URL if page == 1 else f"{LIST_URL}?{PAGE_PARAM}={page}"
        html = http_get(url)
        articles, has_next = parse_list_page(html)
        new_count = 0
        for art in articles:
            if art["slug"] not in seen:
                seen.add(art["slug"])
                all_articles.append(art)
                new_count += 1
        print(f"  列表第 {page} 页: 本页 {len(articles)} 篇, 新增 {new_count} 篇, "
              f"累计 {len(all_articles)} 篇, 下一页: {has_next}")
        # 双保险停止条件：没有 Next 链接，或整页都是重复（服务端会把越界页夹回最后一页）
        if not has_next or new_count == 0:
            break
        page += 1
        time.sleep(DELAY)
    return all_articles


def extract_article_content(html):
    """从文章详情页 HTML 提取正文片段（序列化后的 HTML 字符串）。

    注意：blog-post-content 里可能有两个 w-richtext——排在前面的是
    "Key takeaways" 摘要框（blog-key-takeaways 容器内），后面才是正文。
    所以这里排除摘要框、按顺序拼接其余块（正文可能被拆成多块）。
    """
    soup = BeautifulSoup(html, "html.parser")
    nodes = [
        n for n in soup.select("div.blog-post-content div.w-richtext")
        if not n.find_parent(class_="blog-key-takeaways")
    ]
    if not nodes:
        # 兜底：页面里取文本最长的 w-richtext（个别文章结构可能不同）
        candidates = soup.select("div.w-richtext")
        node = max(candidates, key=lambda n: len(n.get_text(strip=True))) if candidates else None
        nodes = [node] if node else []
    return "\n".join(str(n) for n in nodes)


def fetch_article(art, refresh=False):
    """抓单篇文章，落盘 meta.json + content.html。返回 True/False 表示正文是否成功。"""
    art_dir = ARTICLES_DIR / art["slug"]
    art_dir.mkdir(parents=True, exist_ok=True)
    (art_dir / "meta.json").write_text(
        json.dumps(art, ensure_ascii=False, indent=2), encoding="utf-8")
    if not refresh and (art_dir / "content.html").exists():
        return True  # 已有正文，增量跳过
    html = http_get(art["url"])
    content = extract_article_content(html)
    page = (STANDALONE_TEMPLATE
            .replace("__TITLE__", art["title"])
            .replace("__CONTENT__", content))
    (art_dir / "content.html").write_text(page, encoding="utf-8")
    time.sleep(DELAY)
    if not content:
        print(f"    [warn] 未找到正文容器: {art['url']}（已存空 content.html）")
        return False
    return True


def main():
    # 用法: crawl_langchain_blog.py [limit] [refresh]
    #   limit   可选，限制本次抓取正文篇数（测试用）
    #   refresh 可选，写上这个词就无视已有 content.html 全部重抓
    args = sys.argv[1:]
    limit = int(args[0]) if args and args[0].isdigit() else None
    refresh = "refresh" in args
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)

    print("== 第 1 步: 抓取 Recent stories 列表 ==")
    articles = crawl_listing()

    # 更新 index.json（全量重写，保持列表页顺序 = 时间倒序）
    old_index = []
    if INDEX_PATH.exists():
        old_index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    old_slugs = {a["slug"] for a in old_index}
    current_slugs = {a["slug"] for a in articles}
    INDEX_PATH.write_text(
        json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    new_slugs = current_slugs - old_slugs
    print(f"列表抓取完成: 共 {len(articles)} 篇, 相比上次新增 {len(new_slugs)} 篇")

    # 只对没有正文的文章抓详情
    todo = [a for a in articles
            if refresh or not (ARTICLES_DIR / a["slug"] / "content.html").exists()]
    if limit is not None:
        todo = todo[:limit]
    print(f"== 第 2 步: 抓取正文, 待抓 {len(todo)} 篇 ==")
    ok, empty, failed = 0, 0, []
    for i, art in enumerate(todo, 1):
        try:
            if fetch_article(art, refresh):
                ok += 1
            else:
                empty += 1
        except Exception as e:  # noqa: BLE001
            failed.append(art["slug"])
            print(f"    [error] {art['slug']}: {e}")
        if i % 20 == 0 or i == len(todo):
            print(f"  进度 {i}/{len(todo)} (成功 {ok}, 空正文 {empty}, 失败 {len(failed)})")

    print("== 完成 ==")
    print(f"总文章数: {len(articles)} | 本次新增列表条目: {len(new_slugs)}")
    print(f"本次抓正文: 成功 {ok} + 空正文 {empty} + 失败 {len(failed)}")
    if failed:
        print("失败清单: " + ", ".join(failed))


if __name__ == "__main__":
    main()
