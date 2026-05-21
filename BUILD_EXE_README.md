# 如何打包成 Windows EXE

这个项目是一个本地 Flask Web 应用。打包后，双击 `TPD_QMS_Analyzer.exe` 会：

1. 在本机启动一个 Flask 服务；
2. 自动打开浏览器；
3. 在浏览器里访问 TPD/QMS 数据分析系统。

## 一键构建

在 Windows 上解压项目后，双击：

```bat
build_exe.bat
```

构建成功后，EXE 会出现在：

```text
dist\TPD_QMS_Analyzer.exe
```

双击这个 EXE 即可运行。

## 手动构建命令

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install pyinstaller
pyinstaller --clean --noconfirm TPD_QMS_Analyzer.spec
```

## 注意事项

- 必须在 Windows 上构建 Windows EXE。PyInstaller 不是跨平台交叉编译器。
- 第一次启动 one-file EXE 可能比较慢，因为它需要解压内部文件。
- 如果 Windows Defender 提示未知发布者，这是未签名 EXE 的常见现象；正式分发建议购买代码签名证书。
- 如果想让窗口完全隐藏，可以把 `TPD_QMS_Analyzer.spec` 里的 `console=True` 改成 `console=False`，但调试错误会更困难。
