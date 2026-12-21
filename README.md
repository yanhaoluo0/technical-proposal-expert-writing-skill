# technical-proposal-expert

中文正式文档写作 skill：**技术标书、方案设计报告、测试报告、周报**；其余文档走常规兜底。根目录 `SKILL.md` 是唯一入口，skill 内部把它当作强制指令集执行。

## 技术标快速开始

技术标采用[独立项目工作流](references/technical-proposal.md)。让助手使用 technical-proposal-expert 撰写技术标，按选项选择篇幅、资料路径和输出位置。助手负责拆解条款、写作和语义评审，Python 负责资料副本、检索、断点恢复、预算、正式稿检查与 Word 导出。命令不联网调用模型。在线内部库需要运行环境提供已授权的检索连接。

## 用 uv 安装（推荐）

需要 uv 和 Python 3.11 或更高版本。无需 Node.js 或 npm。当前版本从本地仓库或构建好的 wheel 安装，未发布到 PyPI。在联网环境的仓库根目录运行：

```bash
uvx --from . technical-proposal-expert install
uvx --from . technical-proposal-expert doctor
```

默认安装到 `~/.agents/skills/technical-proposal-expert`。Claude Code 用 `--agent claude`，Cursor 用 `--agent cursor`，也可以用 `--dest "/完整路径/technical-proposal-expert"`。同一工具只保留一个副本。检查与更新时沿用安装目标选项。

安装器先在临时目录创建独立 .venv，按锁定的版本和摘要安装二进制依赖，测试中文 Word 读写后放入目标目录。日常使用不需要激活环境、访问软件源或运行 uvx。重新开启助手会话后，试说「用 technical-proposal-expert 写一份技术标，先让我选择篇幅和资料来源」。

更新仓库代码后执行：

```bash
uvx --refresh --from . technical-proposal-expert update
```

update 只处理安装器登记的文件和专用 .venv。其他自定义文件保留。手动改动过受管文件时会停止，先比较差异并在其他路径安装。旧版手动安装的目录不会自动接管。勿将项目成果放入 .venv，更新时会重建整个环境。更新前请停止使用该 Skill 的任务。doctor 检查受管文件摘要、解释器、运行依赖和中文 Word 回读，并提示是否可用 soffice。

## 内网离线部署

**联网准备机**应使用与目标机匹配的操作系统、CPU 架构、CPython 主次版本及兼容的系统运行库。进入仓库，用匹配的解释器执行：

```bash
python3 scripts/build_offline.py
```

将 `dist/technical-proposal-expert-版本-系统-架构-cp版本.zip` 传到内网，完整解压。包内包含安装器 wheel、Skill、知识库、运行依赖 wheels 和 offline.py。无需复制代码仓库、原机 .venv 或 uv 缓存。打包前检查 references、knowledge、examples 中的 Markdown 均允许分发，用户项目请始终存放在仓库外。

**内网目标机**需已有 uv 可执行文件（位于 PATH）和匹配的 CPython，二者不包含在包内。进入解压后的目录执行以下命令，Windows 可将 python3 替换为匹配版本的 python：

```bash
python3 offline.py install
python3 offline.py doctor
```

也可追加 `--agent claude`、`--agent cursor` 或 `--dest 完整目录`。更新时从新版解压目录运行 `python3 offline.py update`。此入口强制 uv 离线、禁用远程索引及 Python 下载，缺失依赖会停止。保留离线包供日后诊断。离线安装包覆盖本地 Skill 和 Python 工具。启用混合检索时另行解压模型包，无需部署检索服务。负责生成标书正文的大语言模型由宿主环境提供。

## 开发与验证

在仓库中直接调试可使用以下命令，无需安装到助手目录：

```bash
uv sync --locked
uv run --locked python scripts/bid.py --help
uv run --locked python -m unittest discover -s scripts
uv build
```

先构建匹配当前解释器的离线包，测试会自动包含空缓存部署、升级保护和缺失依赖检查。安装器入口仅用标准库，运行依赖在 pyproject.toml 的 runtime 组中。更新版本约束后运行以下命令，并一并提交两个锁定文件：

```bash
uv lock
uv export --locked --only-group runtime --no-annotate --no-header -o requirements.txt
```

按页数限制自动复核还需要 soffice 和可用中文字体。通过项目内的 .venv 运行，不要将环境或私有项目打包进 Skill。可参考[设计与验收用例](docs/技术标写作系统设计.md)、[排版样稿](docs/prototype/技术标排版样稿.md)。项目默认独立保存，建议在仓库外创建。不要让旧索引脚本接触原件。

## 1.2 离线 Embedding、混合检索与 Reranker

**首次部署**分两包。代码和依赖通过上面的安装包部署；模型压缩包独立存放，多个项目可共用一份。内网机器上解压后保留 models 目录。无需网络账号、模型服务或 API Key。未主动创建向量索引的项目沿用原词法检索。外部只能查询的库不在此流程中。

在有网络的准备机器从仓库运行以下命令。下载器只访问固定版本的公开模型文件，按 SHA-256 核对后打包。此步骤不读取项目资料。若已有权重，添加 --verify-only 禁止下载。使用或分发前核对模型来源及组织授权，权重不会进入 Git。

```bash
uv sync --locked
uv run --locked python scripts/prepare_models.py dist/models --zip dist/technical-proposal-models-1.2.zip
```

**内网使用**在安装好的 Skill 目录运行。以下 P 是已有项目，M 是已解压的模型目录。新项目先 init/import。所有命令直接使用安装时的解释器，不在内网执行 uv sync。Windows 改用 .venv/Scripts/python.exe。

```bash
P="/工作/甲项目.bid"
M="/离线模型/models"
.venv/bin/python scripts/bid.py "$P" index
.venv/bin/python scripts/bid.py "$P" vectors --models "$M" --encoder bge-small-zh-v1.5 --profile quality
.venv/bin/python scripts/bid.py "$P" search "断线重连后怎样避免重复生成工单" --limit 10
.venv/bin/python scripts/bid.py "$P" context T1
```

**百万切片方案**。将上面的 vectors 命令换为下列命令。模型根目录也可设为环境变量 BID_MODELS。后续新增、停用或重新索引资料后先运行 vectors 更新，复用同模型、同版本文档。切换编码器需重新生成全部向量。更新期间预留第二份向量文件的空间。同一项目串行写入，写后重开 reader。

```bash
.venv/bin/python scripts/bid.py "$P" vectors --models "$M" --encoder potion-multilingual-128M --profile fast
.venv/bin/python scripts/bid.py "$P" search "设备断开后如何恢复同步" --mode quality
```

| 配置 | 实现与边界 |
|---|---|
| bge-small-zh-v1.5 | 中文默认，512 维，量化 ONNX，CLS 向量，查询带检索前缀，最长 512 tokens |
| potion-multilingual-128M | 大库，256 维，静态词向量取均值，全文编码 |
| dense | 按角色和资料限定连续范围，内存映射的 float32 归一化矩阵精确内积 Top K。百万条 256 维约 1.02 GB，扫描成本随库规模线性增长 |
| hybrid | 两路分别召回至少 40 条，按切片 ID 做 RRF 融合，常数 20 |
| fast | mMARCO MiniLM，通常重排 12 条，每对最多 160 tokens |
| quality | BGE Reranker Base，通常重排 20 条，每对最多 512 tokens |

切换 --mode 可选 lexical、dense、hybrid、fast、quality 或 auto。auto 使用项目记录，未建向量时用 lexical。--exact 强制词法。形如 req123456 的单一编号在混合模式下直接走词法。重排结果按交叉编码器与原融合名次做 7:3 加权倒数排名。分页请求合计最多 100，候选深度会随请求数扩大。语义相近不等于支持结论，命中后仍须 fetch 回读。模型来自 [Potion](https://huggingface.co/minishlab/potion-multilingual-128M)、[BGE-small-zh](https://huggingface.co/Xenova/bge-small-zh-v1.5)、[mMARCO](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1)、[BGE reranker](https://huggingface.co/Xenova/bge-reranker-base)，固定版本与摘要见 scripts/bid_vectors.py。

Python 侧在已建向量的项目中调用 `reader.search("业务恢复", mode="quality", limit=10)`。建议长驻同一个 Retrieval 复用模型，CLI 每次新进程需要重新载入权重。项目向量、检索记录和原文均按原始资料权限管理。参见[评测说明与复现](docs/hybrid-evaluation.md)。

## 1.1 本地 search / fetch

安装或升级后，在现有技术标项目上先运行一次 index。不要把原始资料目录当作项目路径。新项目通过 init 与 import 导入用户选择的副本后自动建立索引。

```bash
# 在 Skill 根目录执行。P 指向已有的 .bid 项目。
.venv/bin/python scripts/bid.py "$P" index
.venv/bin/python scripts/bid.py "$P" search "工单重试" "重复受理" --limit 10
.venv/bin/python scripts/bid.py "$P" fetch "上一步返回的切片ID" --neighbors 1
.venv/bin/python scripts/bid.py "$P" context T1
```

Python 调用示例（在 Skill 根目录，使用同一虚拟环境）：

```python
from scripts.bid_rag import Retrieval

reader = Retrieval("甲项目.bid")
hits = reader.search(["主备切换", "恢复时间目标"], role="tender", limit=10)
if hits:
    evidence = reader.fetch(hits[0]["id"], neighbors=1, role="tender")
    print(evidence["file"], evidence["start"], evidence["body"])
```

进程内可复用 reader，更新资料或索引后须重新打开。索引位于项目 work/rag-v1，使用 Tantivy 倒排索引、中文双字、英文和数字、BM25、标题与短语加权、有限的技术同义和关联词扩展。适合本地离线技术文档。未建向量时只走本地词法检索。单字在连续中文中的召回有限，推荐完整技术词和条款编号。查阅[命令说明](references/bid-commands.md)了解过滤、版本、证据引用和自动检索。输入文档、索引和评审记录都应留在授权项目目录。

### 百万切片验收

```bash
uv run --locked python scripts/bench_rag.py --chunks 1000000 --requests 1200 --report report.json
```

生成固定随机种子的 1 万份合成中文工作文本，每份 100 节。临时目录默认自动清理，使用 --keep 新目录可保留并通过 --reuse 复测。报告文件须不存在。运行在单进程串行环境，预热 30 次 search 和 20 次 fetch，搜索 Top 10，六类请求等量（高频词、短语、编号、角色过滤、无命中、多词）。fetch 随机选非首尾切片，逐条回读前中后三段。延迟按最近秩计算，search P95 超过 500 ms 或 fetch P95 超过 100 ms 时非零退出。另计每次独立启动 CLI 的进程耗时，操作系统文件缓存未清空。见[本机实测报告](docs/retrieval-benchmark.json)。该测试不含模型推理、文档解析、全章 context 或多用户并发，不代表真实资料相关性。可用 scripts/test_rag.py 的内置卡片 Top 3 用例扩展业务评测。

## 其他文种和旧版索引说明

下文中的素材库、旧版索引与逐千字确认流程仅适用于非技术标场景。技术标专用工作流优先。

## 为什么有它

写技术标书和设计报告时，最常见的质量问题是「泛泛而谈」：实现方案只有概念词（微服务、高可用、大数据），没有选型理由、机制细节、指标支撑。本 skill 用三件事解决这个问题：

1. **内置知识库**（`knowledge/`）：按技术域组织的「技术卡片」，写作时按技术点/指标关键词**选择性检索**，只读取命中章节，节省上下文
2. **项目素材库**（写作目录下的 `素材库/`）：把招标文件摘编、技术规范、历史标书等放进项目目录，写作时**全文读取**，让内容贴合本项目实事；不设全局素材库，项目写完素材随项目保留或清理
3. **深度写作六问**：每个关键技术点必须回答「解决什么问题 / 为什么这么选 / 关键机制与数据流 / 工程化落地 / 如何验证 / 风险与降级」，禁止用修饰词堆砌替代实质内容

再加上零分点（标书正文禁止分点）、禁词表、「待确认」不编造、交付前复核清单等约束，保证输出有格式、有深度、可核验。

## 兼容旧版的手动安装

仅用于不使用 uv 安装器的情况。技术标还需在对应克隆目录内创建 .venv 并安装 requirements.txt。把整个仓库克隆到 skills 目录，**安装目录名统一为 `technical-proposal-expert`**：

```bash
# Cursor
git clone <本仓库 URL> ~/.cursor/skills/technical-proposal-expert

# Claude Code
git clone <本仓库 URL> ~/.claude/skills/technical-proposal-expert
```

每种工具只装一份。旧的 `software-engineering-docs` 名称已废弃，请删除旧副本，避免列表中出现「两个 skill」。

未自动加载时，在对话里说：`使用 technical-proposal-expert 写【文档类型】`。

## 使用流程

```text
1. 说出文档类型 → skill 匹配唯一场景（标书/设计报告/测试报告/周报/兜底）
2. 确认场合与身份（给谁看、谁写），读取对应 references/*.md
3.（可选）在写作项目目录放素材到 素材库/
4. 运行索引脚本（无参数），生成两个 .index.json
5. 写作：按技术点/指标检索 knowledge，用户素材全文读取，按六问展开
6. 交付前复核：待确认清零、禁词扫描、条款响应、指标一致性
```

直接说要写的文档即可，例如「写技术标书」「出方案设计报告」「写测试报告」「写周报」。类型不明时会先问场景，再读对应 `references/`。

## 素材检索（核心用法）

两份内容来源，规则不同：

| 来源 | 位置 | 加载方式 | 用途 |
|---|---|---|---|
| 内置知识库 `knowledge/` | skill 仓库内 | 按技术点/指标关键词**选择性读取命中行区间** | 通用技术深度 |
| 用户素材 `素材库/` | **写作项目的工作目录**下 | **命中相关即全文读取** | 本项目实事 |

使用步骤：

1. 在**写作项目的工作目录**下创建 `素材库/`（本仓库的 `素材库/` 只是模板与说明），放入希望参考的素材（**仅 `.md` / `.txt`**，可建子目录）。建议放：招标文件摘编、技术规范、历史标书、架构说明、通用技术文档。
2. 生成索引（**无需任何参数**，自动扫描 skill 的 `knowledge/` 与「当前工作目录的 `素材库/`」）：

```bash
# 在写作项目目录下，用 skill 脚本的完整路径运行（无参数）
python <skill目录>/scripts/index_materials.py
```

3. 之后写作时，skill 自动按技术点/指标关键词检索：内置知识读取命中章节，用户素材全文读取。素材有新增/变更时，重新运行一次脚本即可。

规则：

- 项目素材与内置知识冲突时**以项目素材为准**；内置知识用于补足深度
- 索引只是目录（文件清单 + chunk 行区间 + preview），检索后必须**回到源文件读原文**，禁止凭索引编造内容
- 交付正文不出现「参考了某文档」痕迹（除非用户要求），但草稿/plan 中保留「素材使用清单」以便核验
- 素材可能含敏感信息，`.index.json` 已 gitignore，素材文件默认不要提交到公开仓库

## 目录结构

```text
SKILL.md                          # 唯一入口：铁律、工作流、素材检索、六问、交付复核
references/                       # 场景规范（标书/设计报告/测试报告/周报/兜底）
knowledge/                        # 内置知识库（46 份技术卡片与文档模板，按领域分目录，按需检索）
  00-来源登记.md                   # 全部卡片/模板的来源溯源（URL、日期、适用文档）
  文档模板/                        # GJB 438C-2021 拆分的 20 份文档章节骨架（SRS/SDD/DBDD/STR…）
  合规与标准/                      # 标准引用核对表（标准号/状态/日期，不收录正文）
素材库/                           # 素材库模板与说明（实际素材放在写作项目目录）
scripts/index_materials.py        # 索引脚本，零参数运行
scripts/test_index_materials.py   # 脚本测试（标准库，无第三方依赖）
scripts/split_gjb_templates.py    # GJB 438C 模板拆分工具
examples/                         # 写作示例（浅 vs 深对照）
```

## 脚本

| 命令 | 作用 |
|---|---|
| `python scripts/index_materials.py` | 生成 `knowledge/.index.json` 与「当前工作目录」的 `素材库/.index.json`（无参数） |
| `python scripts/test_index_materials.py` | 运行索引脚本测试（当前 16 项，全部通过） |

索引脚本特性：仅支持 `.md` / `.txt`（UTF-8 / GBK）；忽略隐藏文件与其他格式；chunk 带行区间与 preview，便于按需回读；只识别「当前工作目录下的 `素材库/`」，不存在时不报错、仅生成知识库索引。

## 扩展知识库

- **新增领域**：在 `knowledge/` 下建目录（如 `knowledge/视频AI/`），按八段卡片格式写卡片（格式见 [knowledge/README.md](knowledge/README.md)），并在 [SKILL.md](SKILL.md) 的技术路由表中补一行关键词映射
- **新增场景文档**：在 `references/` 下加场景规范，并在 SKILL.md 场景路由表登记
- **其他格式素材**：docx/pdf/xlsx 等先转成 md/txt 再放入 `素材库/`

## 添加素材后如何生成索引

新增 / 修改 / 删除素材后，需要重新生成索引，skill 才能检索到最新内容。脚本**无参数**，**必须在写作项目的工作目录下运行**（脚本只认「当前工作目录下的 `素材库/`」）。

```bash
# 1. 在写作项目根目录创建 素材库/（首次使用）
mkdir 素材库

# 2. 放入素材（仅 .md / .txt，UTF-8 / GBK 均可，允许子目录）
cp 招标文件摘编.md 素材库/
cp -r 历史标书/ 素材库/

# 3. cd 到项目根目录，用 skill 脚本的完整路径运行（无参数）
python ~/.cursor/skills/technical-proposal-expert/scripts/index_materials.py
```

成功时终端会打印形如下面两行：

```text
已生成 knowledge/.index.json：N 个文件，M 个块，共 K 字
已生成 素材库/.index.json：N 个文件，M 个块，共 K 字
```

约束与要点：

- `cd` 到哪个目录，索引的就是哪个目录的 `素材库/`；从 skill 根目录运行只索引内置 `knowledge/`
- 素材目录名固定为中文 `素材库/`，改名（材料 / 资料）会识别不到
- 仅支持 `.md` / `.txt`，其他格式（docx / pdf / xlsx）先转换
- 隐藏文件 / 隐藏目录自动忽略，不用清理
- 当前目录下没有 `素材库/` 时不会报错，只生成 `knowledge/.index.json` 并提示
- 写作时 skill 读取的是已生成的 `.index.json`，索引不用每次都跑；素材有变更时再跑一次即可
- 想验证脚本本身是否健康：`python scripts/test_index_materials.py`（标准库，16 项用例）

## 当前状态与边界

- 知识库已有 46 份内容：20 份 GJB 438C 文档模板 + 26 份技术卡片（微服务 / 云原生 / 大数据 / 物联网 / 测试 / 高可用 / 等保 / 信创 / 数据治理），来源见 `knowledge/00-来源登记.md`；`AI与视频分析 / 低代码与BPM / 移动端` 等目录仍待补充卡片
- 仅旧版索引限 `.md` / `.txt`。技术标另支持 DOCX、文本 PDF、XLSX，扫描件需另做 OCR。
