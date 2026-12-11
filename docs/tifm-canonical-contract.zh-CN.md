# TiFM 全字段规范与语料审计

更新日期：2026-11-04。此文档记录基础字段契约，不代表自动提取准确率或下游训练兼容性已经验收。

## 目的

现有六篇 master 中存在同义顶层字段和少量类型差异。新规范采用字段超集，同时把同一概念统一到一个规范字段，避免新论文继续产生不同字段风格。

当前文件：

- `configs/tifm-canonical-contract.json`：唯一顶层字段、默认值、嵌套字段和旧字段别名。
- `configs/tifm-descriptor-vocabulary.json`：由命名规范工作簿的 `精选` 与 `备份` 合并得到。
- `configs/tifm-workbook-contract.json`：六个标准审核 sheet 及其固定列顺序。
- `backend/tifm_schema.py`：字段归一化、模板生成和只读审计。
- `backend/tifm_export.py`：canonical draft、标准 Excel 工作簿和单篇 ZIP 生成。
- `backend/paper_draft.py`：把 Paper extraction 候选组装成明确标记为 draft 的 canonical master。
- `scripts/audit_tifm_corpus.py`：六篇 master 的结构与描述符缺口审计。
- `scripts/build_descriptor_vocabulary.py`：从工作簿重建受控词表。
- `scripts/export_tifm_packages.py`：批量生成标准包。

## 字段原则

1. 每篇 master 包含全部规范顶层字段。
2. 标量缺失使用 `null`，数组缺失使用 `[]`，对象缺失使用 `{}`。
3. 禁止用字符串 `"none"` 表示缺失。
4. 缺失原因使用现有状态字段区分 `not_reported`、`not_applicable`、`not_measured`、`deferred`、`extraction_failed` 和 `unknown`。
5. 标准 Excel 的缺失单元格统一显示 `not_reported`；机器读取仍以 `null` 和对应状态字段为准。
6. 论文缺少某类性能或表征不是排除条件，只影响该论文能支持的任务。
7. 旧字段仅在导入时识别，不写入规范输出。
8. 未预期的新事实只能进入受控 `extensions`，LLM 不得自行创建顶层字段。
9. 规范变更需要提升 contract 版本，并重新运行全部回归审计。

当前归一规则：

| 规范字段 | 可导入的旧字段 |
| --- | --- |
| `paper_metadata` | `paper_info`, `bibliographic_metadata` |
| `material_system` | `alloy_system` 字符串 |
| `composition_records` | `composition` |
| `processing_stage` | `round`, `round_stage` |
| `characterization_modality_status` | `modality_status` |

`paper_metadata.authors` 统一为数组；旧版分号字符串会按分号拆分。`author_list_status` 明确区分完整作者列表、仅第一作者和未报告。

## 描述符词表

`精选` 中的词标记为 `approved`，只在 `备份` 中出现的词标记为 `candidate`。`制定中` 暂不导入正式词表。类别和别名均保留来源单元格，方便后续人工核对。

当前合并结果：

- 155 个唯一规范词。
- 21 个 `approved`，134 个 `candidate`。
- 71 个词尚未能自动归入明确语义类别，保留为 `unclassified`。

只有 `approved` 词可以进入最终 `normalized_terms`。论文新词、候选词和未能映射的词继续留在 `review_candidate_terms`。

## 当前六篇审计结果

运行命令：

```powershell
& 'D:\TiFigureLab\runtime\venv\Scripts\python.exe' -m scripts.audit_tifm_corpus `
  --source-root 'C:\path\to\Ti\JSON' `
  --output 'outputs/tifm-canonical-audit.json'
```

2026-11-04 结果：

- 6 篇 master 均可归一化。
- 65 个规范字段在源文件中直接缺失，但可由统一默认结构补齐。
- 14 次旧字段别名使用。
- 0 个未知顶层字段。
- 0 个未知嵌套字段。
- 0 个值或字段名使用字面量 `"none"`。
- 2 次可解释的类型归一：P008 范围外对象转数组，P020 作者字符串转数组。
- 112 个唯一描述符候选无法精确匹配合并词表，需要人工归并或确认新词。

详细结果见 `outputs/tifm-canonical-audit.md` 和同名 JSON。

## 标准包

程序现在可以从已导入的 TiFM reference master 生成：

- `Pxxx.canonical.json`：完整顶层字段、旧别名归一后的副本。
- `Pxxx.standard.xlsx`：`EBSD_state`、`image_scale_calibration`、`image_file_manifest`、`property_manual_extraction`、`XRD`、`microstructure_quantification` 六个工作表。
- `manifest.json`：源 master、canonical JSON 和 Excel 的 SHA-256，契约版本、sheet 行数和审计摘要。
- `Pxxx.zip`：以上三个文件的交付包。

工作台导入参考 master 后，可在 **TiFM reference** 下点击 **Export standard TiFM package**。Paper extraction 任务完成字段映射后，也可在任务面板点击 **Export linked-reference standard package**。该任务级入口只导出映射所关联的 reference master，不会把待审候选或映射建议自动写入 master。输出写入数据目录的 `exports/`，不会覆盖原 master。

Paper extraction 任务只要有候选记录，还可点击 **Export canonical draft package**。它会：

- 从当前候选组装 `paper_level_fact_archive_draft`；
- 为缺少正式 sample ID 的候选生成 job-scoped `DRAFT_SAMPLE_*` 临时 ID；
- 保留所有 `needs_review`、`accepted`、`rejected` 状态及人工修订；
- 设置 `is_final_master=false`、`is_training_jsonl=false`、训练可用性为 false；
- 生成 canonical JSON、标准六表 Excel、manifest 和 ZIP。

当前 P016-LIVE-03 真实任务已生成 4 个草稿样品和 16 条待审性能记录，没有自动批准任何一条。

六篇真实样例已生成并检查：36 个 sheet 的表头全部匹配契约，行数与源数据一致；P021 属性和 P008 XRD 工作簿已做独立渲染检查。

## 尚未完成

- linked-reference 入口要求已保存的 reported-value mapping 与任务当前 revision 一致。
- draft 入口已能组装候选，但尚未把这些候选自动合并为新的 final master。
- draft 当前主要覆盖文字报告值和组织定量候选；图像、XRD、工艺和冷却条件仍需进一步结构化并绑定。
- 现有 `TiFM_master_self_contained_v0.1` 读取器仍只识别旧版本结构。
- 下游真实训练读取器尚未提供，因此尚不能确认最终导出 profile。
- 描述符类别的自动推断只是整理辅助，不能代替领域人工审核。
- 需要为 112 个未匹配描述符逐步建立别名、拆分复合标签、移出样品名和处理状态。
