"""DESL: Divergent Expansion and Schema Linking for ambiguity-aware Text-to-SQL.

Layout
------
``desl.config``     one YAML describes a run; no per-experiment scripts
``desl.llm``        OpenAI-compatible clients (vLLM, DeepSeek, SiliconFlow) + offline stub
``desl.prompts``    verbatim extracted prompts, rule profiles, render helpers
``desl.data``       dataset loading (vendored AmbiQT/Ambrosia plumbing) behind one facade
``desl.linking``    symbolic matching, validation/repair, merge, content index
``desl.stages``     the four pipeline stages
``desl.eval``       evaluation protocol behind a thin driver
``desl.baselines``  single-call direct baseline
"""

__version__ = "1.0.0"

__all__ = ["__version__"]
