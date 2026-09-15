# Credits

yellowhammer began at the [LLM Hackathon for Applications in Materials and
Chemistry](https://github.com/bocarsly-group/llm-hackathon-2024) (2024) as
*yeLLowhaMMer: A Multi-modal Tool-calling Agent for Accelerated Research Data
Management*, by the Bocarsly group and collaborators.

- **[`bocarsly-group/llm-hackathon-2024`](https://github.com/bocarsly-group/llm-hackathon-2024)**
  — the original Streamlit tool-calling agent. Its two challenge tasks
  (`challenges/labbook.md`, `challenges/xrd.md`) remain the acceptance criteria for this
  repository and are reproduced in `tests/challenges/`.

- **[`datalab-org/yellowhammer`](https://github.com/datalab-org/yellowhammer)** — the
  Jupyter cell-magic version.

- **[`yue-here/yellowhammer@refactor/langchain-to-pydantic`](https://github.com/yue-here/yellowhammer/tree/refactor/langchain-to-pydantic)**
  — the pydantic-AI rewrite by Yue Wu. Its `utils.process_item_for_chat()` is the direct
  ancestor of `compact_item()` in `skills/yellowhammer/scripts/_dlcore.py`, which carries
  a full provenance note and an account of what changed and why.

- **[*datalab*](https://github.com/datalab-org/datalab)** and
  **[`datalab-python-api`](https://github.com/datalab-org/datalab-python-api)** — by
  Matthew Evans, Joshua Bocarsly and the datalab development team.

Developed against the public demo deployment at <https://demo.datalab-org.io>.
