# DESL：面向歧义问题的 Text-to-SQL

[English](README.md) · **简体中文** · [论文](https://doi.org/10.1177/24056456261514066)

DESL 为存在多种合理解读的自然语言问题生成**一组候选 SQL 查询**。它先扩展问题的语义，再将相关概念映射到数据库中的表、列和值，最后为不同解读生成 SQL，无需微调语言模型。

## 方法管线

![DESL 论文管线图：语义扩展、模式链接、意图解释和 SQL 生成](docs/figures/desl-pipeline.png)

*论文图 2：“每本杂志都有的类别是哪些？”既可以指每本杂志及其对应类别，也可以指所有杂志共有的类别。*

| 阶段                                  | 作用                                                                                | 产出             |
| ------------------------------------- | ----------------------------------------------------------------------------------- | ---------------- |
| **1. 发散式语义扩展（DSE）**    | 识别问题中的关键实体，提出语义相关的表达。                                          | 实体及其语义关联 |
| **2. 神经符号模式链接（NSSL）** | 结合语言模型提出的候选、模糊匹配和库内值提示，并依据实际数据库校验候选链接。        | 经校验的模式链接 |
| **3. 意图解释**                 | 根据模式链接和相关表结构，区分问题的不同合理解读。                                  | 自然语言解释     |
| **4. SQL 生成**                 | 为每种解读生成候选查询。`sql_variants` 设置每种解读在单次调用中请求生成的查询数。 | SQL 候选集       |

## 快速开始

在 Python 3.10+ 的虚拟环境中，从仓库根目录运行：

```bash
python -m pip install .
desl run --config example/offline.yaml --input example/case.json --run-id example-offline
desl eval --predictions artifacts/example-offline/sql.json --dataset ambrosia
```

[SQLite 示例](example/README.md)跑完四个阶段，并打印两种解读对应的 SQL。示例使用固定的模型回包，不需要 GPU、模型服务或下载基准数据。对这一条合成题执行评分，预期 **One Found** 和 **All Found** 均为 100%。

如需调用自己的模型，把[端点配置模板](example/config.template.yaml)复制为 `example/config.local.yaml`，分别填写各阶段的模型和端点。字段含义见[配置指南](docs/configuration.md)，vLLM 与托管 API 的设置见[模型配置](docs/models.md)。

## 数据集与评测

仓库包含基准数据适配和独立的评测代码。`run` 根据基准数据生成预测；`eval` 比较预测 SQL 与参考 SQL 的执行结果。写法不同但执行结果等效的 SQL 也可得分。**One Found** 表示候选查询至少覆盖一种参考结果；**All Found** 表示覆盖全部参考结果。

- **准备数据**：Ambrosia、AmbiQT 的下载来源和 SQLite 目录结构见[数据说明](docs/data.md)。
- **核对论文结果**：见[论文实验](docs/results.md)，其中介绍了论文的主要对比，并区分了用既有预测重算指标与重新生成预测。

## 仓库结构

| 目录                                                                 | 内容                        |
| -------------------------------------------------------------------- | --------------------------- |
| [`desl/stages/`](desl/stages/) 和 [`desl/linking/`](desl/linking/) | 四阶段生成流程与模式链接    |
| [`desl/prompts/`](desl/prompts/) 和 [`desl/llm/`](desl/llm/)       | 提示词组装与模型调用        |
| [`desl/data/`](desl/data/) 和 [`desl/eval/`](desl/eval/)           | 基准数据适配与 SQL 执行评测 |
| [`configs/`](configs/) 和 [`tests/`](tests/)                       | 实验配置与代码测试          |

## 引用

```bibtex
@article{desl_webintelligence,
  title   = {{DESL}: Divergent Expansion and Schema Linking for Ambiguity-Aware Text-to-{SQL} Generation},
  journal = {Web Intelligence},
  doi     = {10.1177/24056456261514066},
  note    = {In press}
}
```
