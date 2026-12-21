# 技术标项目命令（供助手执行）

用 Skill 所在目录的绝对路径替代 S，P 为用户选定的独立项目目录。使用安装 requirements.txt 的 Python 3.11+，优先 Skill 下的 .venv。Windows 使用 Scripts/python.exe。下文的 bid 代表如下命令，路径与参数分开传递，禁止将用户输入当作脚本执行。

```bash
"$S/.venv/bin/python" "$S/scripts/bid.py" "$P" status
```

命令返回 JSON。只用本工具创建的受管项目，按顺序执行，一次只允许一个写入者。出错停止关联步骤并说明原因，不以绕过校验的方式出正式稿。向标准输入发送 UTF-8，不把受限材料放在命令行。项目记录、工作文本、索引和底稿仅限本项目。

## 项目和资料

- `bid scan 路径1 路径2` 在 init 前即可预检。目录递归，显示数量、字节和跳过项。选择散文件时不要把项目文件写进其原目录。若无本地资料跳过。
- `bid init` 新建项目，已有目录拒绝覆盖。仅在明确选择内置卡片时加 `--builtin`。续写直接用 status，未建立计划时读 sources/manifest.json 和 project.json 继续。
- `bid import tender 路径1 路径2` 单次导入同用途文件。角色为 tender 招标依据、proof 已核实能力证明、reference 历史参考、draft 原稿、style 样式参考。按 added 里的 ID 追溯。原件只读，副本在 sources/snapshots，后续清洗改 work/text。粘贴条款可直接写入计划，origin 记用户粘贴位置。检查 issues 和 skipped，抽查表格、跨页内容、扫描图及 Excel 公式结果。无本地材料不调用 import。
- `bid style 资料ID` 查看样式副本的页边距、内置样式中明确设置的字号和字体。空值需另核，支持项写入计划 word。不会完整复制模板。
- 技术标 1.1 起使用 Tantivy 本地索引。旧项目先执行 `bid index`，从已导入的工作副本建库，勿重读用户原件。import、retire 自动增量更新。手改工作文本后先 index 再检索。新版不使用旧 work/index.sqlite，迁移不会删除旧数据。
- `bid search "业务请求号" "重复受理" --limit 10` 返回按相关性排序的候选数组。支持 `--role tender`、`--source 资料ID`、`--offset 10`、`--exact`（只查规范化词元短语，关闭扩展与部分命中，多词按或连接）。limit 为 1–100，offset 为 0–1000。id 是切片 ID，source 是资料 ID，含 file、title、role、start、end、revision、score、body。不把分数当成置信度或证明。数字、单位和否定条件须对照原文。
- `bid fetch 切片ID --neighbors 1` 以 id 定位版本，核对项目工作文本对应字节，取回命中正文与同来源前后各一段。可选 `--role`、`--source` 限定范围，neighbors 为 0–8。start/end 是工作文本行号（从 1 开始，含两端），byte_start/byte_end 为 UTF-8 字节区间（从 0 开始，右端不含）。保留 PDF 页、DOCX 段落或表行、工作表及单元格标记。抽取文本不代表原始文件完整版式。长行切片有重叠，引用时去重。
- `bid context T1` 默认根据 focus 或标题及关联条款生成至多 5 个查询。任务可填 `"queries":["故障恢复 判定条件","重复受理 异常路径","验收方法"]`（最多 8 条）及 search_role、search_source。retrieval 为多查询排名融合、去重、限量并经 fetch 核对的候选证据，最多 6 条，同一来源最多 2 条。空数组表示未命中。强制依据须额外按 tender 查，证明按 proof 查。无额外检索授权时按允许来源限制，必要时用 `--no-search` 或 queries 空数组。额外检索只在授权的本地项目内进行。
- 采纳本地技术依据时，用 fetch 检查前提及边界，在任务 sources 登记本地来源 ID（内置卡片除外），另填 `"citations":[{"id":"命中切片ID","quote":"切片内的连续原文","claim":"该段支持的结论"}]`，提交 plan 后重新读取 context。pinned 为锁定的依据。只对允许留存的本地资料使用，绝不把受限在线库内容填入这些字段。对要求本地依据的任务设 `"require_citations":true`。缺证、引文不符、切片版本失效、资料停用会阻断通过。程序只验证原文存在，评审还须核实结论是否成立。
- 更新资料先 import 并核对，再 `bid retire 旧ID ...`。停用不删除原始快照。若报索引过期，先 index，重新 search 和 fetch，核对新版依据和引用，再重审。不得用旧缓存绕过。单项目只允许一个写入者，禁止并行更新资料和计划。

## 1.2 离线向量与重排

首次有授权本地文档时，给「中文精度优先 / 百万库日常检索 / 仅词法」选项。询问已解压的模型根目录（直接含四个模型子目录），已配置 BID_MODELS 时可沿用。不要扫描其他目录或自行联网下载。没有模型时明确说明尚未启用，提供「指定模型包 / 本次仅词法」选项。禁留存的在线资料不可向量化。

1. 同批 import 结束后执行一次 `bid vectors --models 模型目录 --encoder bge-small-zh-v1.5 --profile quality`。中文精度优先默认使用这一组。大库可选 `bid vectors --models 模型目录 --encoder potion-multilingual-128M --profile fast`。命令会读取本项目工作文本和已启用的内置卡片，批量建立向量索引。索引、模型和引用资料都在本地，不向外部发送查询。
2. 后续 `bid search` 和 `bid context` 自动使用已建索引。按需给 search 加 `--mode lexical`（BM25）、dense（仅向量）、hybrid（双路融合）、fast（轻量重排）或 quality（精度重排）。任务里的 search_mode 也支持同样设置。切换重排无需重算向量。重点章节可用 quality 复核日常结果。--exact 始终走词法。混合查询 offset + limit 不超过 100，建议一次取 10 条并在结果内选择。
3. 每批 index、import 或 retire 后再执行 `bid vectors`，复用未变更文件的向量并重建映射，之后重开 reader。更换模型位置时显式传 --models 并核对 BID_MODELS。更新失败、模型缺失或版本不符时报告原因，禁止冒充混合结果。资料全部停用后不再查询旧索引。
4. 相似度及重排分数只用于排序。向量检索可能为无关问题返回近邻，只有 fetch 核实了原文、工况、对象、版本和适用边界后才准引用。先核对原始条款与证明附件，再补技术参考。不得根据模型名或命中分断言合规。精排有 token 长度上限，核对长段时须回读完整切片与上下文。

## 规划

首次用 `bid plan` 从标准输入写完整 JSON，后续以 state/plan.json 为准，保留其他字段，修改后重新提交完整计划。先记录用户选择，使用实际材料替换下方演示值。例中来源为粘贴内容，引用本地资料时每节 sources 必须列齐 manifest 中实际使用的 ID，内置卡片只在 evidence_locations 中记路径及行号。线上资料按权限处理。

```json
{
  "title": "工单系统技术方案",
  "length": {"mode":"about","target":3000},
  "choices": {"scope":"指定章节","pace":"试写后自动","references":"仅内置"},
  "global_rules": {"identity":"乙方技术负责人","terms":["业务请求号"]},
  "basis_confirmed": true,
  "blockers": [],
  "requirements": {
    "R1": {"text":"说明故障恢复后的工单核查机制","origin":"用户粘贴第1段","mandatory":true,"score":"恢复可行性","primary":"T1","attachment_required":false}
  },
  "decisions": {"D1":{"status":"已确认","text":"用业务请求号核对原有工单"}},
  "tasks": [
    {"id":"T1","title":"一、工单核查","level":1,"weight":3,"requirements":["R1"],"decisions":["D1"],"sources":[],"required_terms":["业务请求号"],"focus":"覆盖超时重试和未决状态","evidence_locations":[]}
  ],
  "word":{"body_font":"宋体","heading_font":"黑体","body_pt":12,"line_pt":22,"margins":[3,2.5,2.5,2.5],"sizes":[20,16,14,12,12],"chapter_break":true}
}
```

- length.mode 为 about、min、max、range（另填 min、max）、pages（另填 pages 页数上限）。target 必填正整数，页数模式填试排估算字数；其他模式也可同时加 pages。Word 的 margins 依次为左、右、上、下，单位厘米。sizes 为题名与四级标题的磅数。Mac 无宋体黑体时可选 Songti SC、Heiti SC。
- 任务按数组顺序合稿，标题含实际编号。每个任务有实质正文，level 1–4，weight 为正整数相对篇幅，可用计划字数。子标题也可留在任务正文中。用同一决策 ID 关联所有相关节，跨章指标与单位在 decisions 统一定义，须原样出现的文本用 required_terms。各任务用 summary 概括其上下游接口和结论，context 自动带出相邻摘要。对措辞固定的指标可加 metrics，例如 `[{"label":"年可用性","unit":"%","expected":"≥99.9%"}]`，检查紧跟标签的数字、比较符和指定单位。其他表达和跨单位换算必须另做语义核查。status 的 warnings 提示重复长段和禁词，按招标例外逐项复核。上下游依赖写入任务字段，约束变更时一并更新。使用全局规则记录跨全书适用的硬性条件。
- 所有条款都要安排主答位置。需要附件时设置 attachment_required 为 true，attachment 填已核验且允许提交的附件定位，不得用参考文献替代。未核对招标依据时 basis_confirmed 为 false。所有未解决的硬性问题都要放进 blockers 字符串数组。脚本不能判断材料真实性及条款提取是否完整，必须语义核查。

## 逐节与交付

1. `bid status` 将字数、剩余预算、矩阵和阻塞项写入 review/status.json。suggested 是未通过任务的动态预算。即使预算为零也须解决未响应条款。按任务依赖顺序恢复。
2. `bid context T1` 读取对应要求、技术决策、当前版本、历史评审以及校验值 stamp。按需补读相关节，不整库载入。依据变化更新 plan。
3. `bid save T1` 从标准输入保存完整小节，覆盖语义为新建历史版本。不要重复任务标题，不输入 Markdown 样式、内部注释或列表。空行分段，正文内更低一级标题用相应数量井号，例如 level 1 下用三个井号。要强制分点时用招标规定的纯文本序号。
4. 再取 context，独立审查刚保存的正文。用 `bid review T1` 输入 JSON，stamp 必须复制最新值，evidence 为本节每个要求各一段可在正文中查到的原句。例如：
   `{"stamp":"实际值","pass":true,"notes":"说明逐项审查结论、验收依据和边界","evidence":{"R1":"实际给分句"}}`。
   未通过时用 `{"stamp":"实际值","pass":false,"notes":"具体位置、问题和修订动作"}`。只在核实后通过。正文、关联要求、决策或依赖的工作副本变化会使旧评审过期。
5. `bid export --draft` 可输出内部草稿。正式版先 status，再 `bid export`，成功后报告 output 路径。输出文件独立编号，回读核对文本。指定页数上限时需要 soffice，正式稿按本机渲染验证，缺字体、转换失败或页数超标则不放行。按投标指定环境复核分页。未指定页数时仍需预览复核排版。
