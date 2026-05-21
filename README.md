# TPD/QMS 数据分析系统（拆分版）

这个版本把原来的单个 HTML 文件和单个 Python 文件拆成了更容易维护的项目结构。

## 目录结构

```text
tpd_qms_refactored/
├── app.py                         # Flask 启动入口
├── requirements.txt               # Python 依赖
├── templates/
│   └── index.html                 # 页面模板（只保留 HTML 结构）
├── static/
│   ├── css/
│   │   └── styles.css             # 原 <style> 中的样式
│   └── js/
│       └── app.js                 # 原 <script> 中的 JavaScript
└── tpd_app/
    ├── __init__.py                # Flask app factory 与蓝图注册
    ├── processors.py              # TPDDataProcessor / MultiTempDataProcessor 核心数据处理类
    ├── plotting.py                # fig_to_base64 绘图辅助函数
    └── routes/
        ├── main.py                # 上传、热图、TPD 曲线、积分、线性度、单峰、批量分析
        ├── gaussian.py            # 自动/手动高斯拟合相关接口
        └── multitemp.py           # 多温度数据集与多温度对比接口
```

## 运行方式

```bash
cd tpd_qms_refactored
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

打开浏览器访问：

```text
http://127.0.0.1:5000
```

## 拆分原则

- 前端：只把 HTML、CSS、JavaScript 分离，未改动页面功能逻辑。
- 后端：把数据处理类、绘图工具和路由按功能拆分。
- 核心数据处理代码（QMS 读取、TDMS 温度读取、温度插值、质量通道信号提取、多温数据处理等）保持原样迁移。
- 原 API 路径保持不变，例如 `/upload`、`/plot_tpd_curves`、`/gaussian_fit_preview`、`/compare_multitemp_results` 等。
