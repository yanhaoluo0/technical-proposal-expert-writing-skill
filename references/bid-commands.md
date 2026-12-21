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
- `bid search 关键词 同义词 --limit 6` 对激活的工作副本和已启用卡片按正文、标题和文件名匹配排序。可加 `--role tender` 等，内置为 builtin。返回来源 ID、工作文本起止行和原段。用词拆分查询，回查相邻行，长行有重叠。内置路径相对 knowledge/。不要将预览当作完整招标依据。
- 手动处理工作文本后用 `bid index` 重建索引。更新资料先 import，确认新副本可用再 `bid retire 旧ID ...`。仅停用，不删快照。索引重建失败先重试 index，禁止继续使用旧结果。招标材料变动后必须重新核对依据与计划。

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
