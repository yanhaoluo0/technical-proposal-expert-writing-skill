# 本地混合检索评测

百万切片建议从 Potion + fast 开始。若更重视候选段落的相关性，可在同一索引上按次使用 `--mode quality`。对内置中文技术资料，首选 BGE-small-zh + quality。两套语料的题目与命中定义不同，结果应分开解读。

## 100 万切片性能

[逐类耗时与分位数](hybrid-performance.json)来自 Apple M1、16 GB、macOS arm64、Python 3.14.6，ONNX Runtime 使用 CPU。固定随机种子生成 10,000 份文档，每份 100 段，共 10 个主题。全部切片实际编码为 256 维 Potion 向量，精确余弦检索，向量文件 1,024,000,128 字节。本次 BM25 建库约 88 秒，向量生成约 80 秒。更新时需留出另一份索引空间。

单进程串行调用 Python，每种模式预热 12 次，随后 search 取前 10 条，常用词、短语、编号、角色过滤、缺失编号、多词各 50 次。两类编号走词法匹配，四组均有 50/50 个有效编号排第一，缺失编号均返回空。单列其余 200 次以反映实际执行语义检索时的耗时。

| 模式 | 300 次 P95（毫秒） | 排除编号 P95（毫秒） | 500 毫秒目标 |
|---|---:|---:|---|
| BM25 | 52.497 | 59.227 | 通过 |
| BM25 + Potion 融合 | 78.428 | 84.040 | 通过 |
| 融合 + fast 重排 | 206.681 | 208.337 | 通过 |
| 融合 + quality 重排 | 781.824 | 854.084 | 未通过 |

fetch 预热 20 次，随机选取非边界切片 1,200 次，逐次检查前后各一段，P95 为 **0.632 毫秒**，满足 100 毫秒目标。计时不含定位 ID 的搜索。结果适用于本机常驻进程。CLI 冷启动、并发、完整章节生成、长问句及其他硬件需另测。尤其是长文本重排，耗时会随输入长度变化。

## 主题命中与漏检

[百万库改写题](semantic-topics.json)共 30 道。[逐题排名](semantic-million.json)以切片标题含目标主题为命中。Hit@K 统计前 K 条至少一次命中的题数，Precision@10 表示前十条中标题匹配的平均比例。

| 模式 | Hit@1 | Hit@3 | Hit@10 | Precision@10 |
|---|---:|---:|---:|---:|
| BM25 | 18/30 | 19/30 | 19/30 | 61.33% |
| Potion 向量 | 20/30 | 20/30 | 21/30 | 66.00% |
| 融合 | 18/30 | 23/30 | 24/30 | 63.67% |
| fast | 22/30 | 23/30 | 24/30 | 65.00% |
| quality | 22/30 | 22/30 | 24/30 | 69.00% |

fast 的六个漏检涉及工单追踪、复制进度、后台生成报表、导入格式校验、服务降级与流量恢复。例如“大表下载要等很久，如何放到后台生成？”没有在前十条找到“报表导出”。遇到此类问题，建议结合评分条款补查“报表导出 异步任务”，再 fetch 核对。重排只能调整已召回候选，无法补回候选集之外的证据。

## 中文技术资料

内置 52 份资料共 1,158 段，[32 道问题](retrieval-questions.json)按命中文件名片段判定。MRR@10 对首个正确文件的排名取倒数并求平均，前十未命中记零。详见 [BGE 结果](semantic-cards-bge.json) 和 [Potion 结果](semantic-cards-static.json)。

| 模式 | Hit@1 | Hit@3 | Hit@10 | MRR@10 |
|---|---:|---:|---:|---:|
| BM25 | 19/32 | 25/32 | 30/32 | 0.7025 |
| Potion + fast | 24/32 | 29/32 | 29/32 | 0.8281 |
| Potion + quality | 23/32 | 30/32 | 31/32 | 0.8268 |
| BGE-small-zh + fast | 20/32 | 30/32 | 31/32 | 0.7649 |
| BGE-small-zh + quality | 26/32 | 30/32 | 32/32 | 0.8776 |

百万库使用模板合成，BGE-small-zh 编码器仅在小库实测。两套小题集均未逐段标注，命中文件或主题无法证明段落足以支撑投标承诺。正式验收建议另取未参与调试的历史评分条款，标注可引用原文、版本、来源及无证据问题，分别检查前十条有效证据命中率、旧版本误引和无依据承诺。标注与结果留在内网。

## 复现

从仓库根目录运行，预先按 [README](../README.md) 准备依赖与模型。以下命令使用独立临时目录，生成的项目可在复测后删除。评测脚本仅使用合成库与内置资料。题集报告包含逐题结果，其耗时含首次加载，请用专门的性能报告验收延迟。

```bash
PY=.venv/bin/python
M="$PWD/dist/models"
D=$(mktemp -d)
echo "$D"
"$PY" scripts/bench_rag.py --requests 60 --keep "$D/million.bid"
"$PY" scripts/bid.py "$D/million.bid" vectors --models "$M" --encoder potion-multilingual-128M --profile fast
"$PY" scripts/bench_hybrid.py "$D/million.bid" --requests 300 --report "$D/performance.json"
"$PY" scripts/bench_hybrid.py "$D/million.bid" --cards docs/semantic-topics.json --field title --report "$D/topics.json"
"$PY" scripts/bid.py "$D/cards.bid" init --builtin
for encoder in potion-multilingual-128M bge-small-zh-v1.5
do
  "$PY" scripts/bid.py "$D/cards.bid" vectors --models "$M" --encoder "$encoder" --profile quality
  "$PY" scripts/bench_hybrid.py "$D/cards.bid" --cards docs/retrieval-questions.json --report "$D/$encoder.json"
done
```
