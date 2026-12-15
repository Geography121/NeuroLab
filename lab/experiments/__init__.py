"""可复现实验运行记录（A6-2 起）。

本包只负责「运行一次模型并保存产物」，不实现任何神经模型方程：

- 模型实现永远来自 `lab.sim.*`（当前为 `lab.sim.lif`）；
- 产物写入 `data/runs/<run-id>/`，该目录不进 Git；
- 不 import Django，不读写数据库，不依赖 marimo。

LIF 运行记录入口：`lab.experiments.lif_run`。
"""
