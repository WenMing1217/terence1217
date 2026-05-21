# v3 修改说明

本版本只做两类修改：

1. QMS CSV 读取函数改为通用读取器，兼容 Profile / Bar / MID 三种格式。
   - 新增 `_split_csv_line()` 和 `_parse_mass_from_col()`。
   - `TPDDataProcessor.load_qms()` 会自动查找 `Data` 行，并读取下一行为数据表头。
   - 兼容普通质量数列名，例如 `1.00`，也兼容 MID 列名，例如 `Scan 1 : mass 1.00`。
   - `load_qms_profile()` 保留为旧接口兼容包装，不影响原有调用。

2. 网页顶部和上传区域做了轻量排版优化。
   - Profile / Bar / MID 三个模式按钮不再显示“开发中”。
   - QMS 上传说明改为支持三种 CSV 格式。
   - 不新增、不删除分析功能；所有后续分析按钮和接口保持原样。

核心数据处理、绘图、拟合、积分、批量分析、多温度对比等逻辑未改动。
