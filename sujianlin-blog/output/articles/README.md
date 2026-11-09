# 分类说明（按科学空间站点自身的分类口径）

目录名 = 站点侧栏的分类名（"生活/情感" 去掉斜杠写作"生活情感"）。

| 目录 | 站点 Slug | 内容说明 | 文章数（2026-10-11 实测） |
|------|-----------|----------|--------------------------|
| 信息时代 | Big-Data | **AI/NLP/LLM 主阵地**：Attention、MoE、Muon、Scaling Law、RoFormer、Transformer 等 | 439 |
| 数学研究 | Mathematics | 数学推导向的 ML/优化文章（与信息时代大量交叉，Muon/MoE 系列两边都有） | 422 |
| 生活情感 | Life-Feeling | 生活/情感随笔 | 173 |
| 天文探索 | Astronomy | 天文 | 134 |
| 物理化学 | Phy-chem | 物理/化学 | 87 |
| 图片摄影 | Photograph | 摄影 | 59 |
| 千奇百怪 | Everything | 杂谈 | 52 |
| 问题百科 | Questions | 问答 | 29 |
| 生物自然 | Biology | 生物/自然 | 26 |
| 资源共享 | Resources | 资源分享 | 26 |

注意：

- 全站共 **1341 篇**（去重后；一篇文章可属多个分类，归入主分类目录，
  全部分类记录在各篇 `meta.json` 与 `index.json` 的 `categories` 字段）。
- 想程序化筛出全部 AI 文章：按 `categories` 含 "信息时代" 或 "数学研究" 过滤 `index.json` 即可。
