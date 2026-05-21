# Modification Notes v4

## 本次新增

1. 在“开始分析”按钮和功能标签页之间新增“图片文字大小设置”模块。
   - 输入统一字号后，后续生成的所有 matplotlib 图片都会应用到标题、x/y 坐标轴 label、图例文本、坐标轴刻度和图内注释。
   - 字号设置会保存在浏览器 localStorage 中，刷新页面后仍会保留。

2. 在“TPD曲线绘制”模块中新增“输出范围模式”。
   - 默认：按原始完整范围输出曲线，但仍应用全局字号。
   - 手动截取：输入 X起始、X终止、Y起始、Y终止 四个参数后，仅显示指定坐标范围。
   - 对数坐标下会校验 Y起始 必须大于 0。

## 涉及文件

- `templates/index.html`
- `static/css/styles.css`
- `static/js/app.js`
- `tpd_app/plotting.py`
- `tpd_app/routes/main.py`
