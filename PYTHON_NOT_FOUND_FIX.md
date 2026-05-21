# Fix: Python was not found on Windows

This error means Windows cannot find a real Python installation when `build_exe.bat` tries to create a virtual environment.

## Recommended fix

1. Install Python 3.10 or newer from the official Python Windows download page.
2. In the installer, tick **Add python.exe to PATH**.
3. Close and reopen Command Prompt or PowerShell.
4. In the project folder, run:

```bat
build_exe.bat
```

## If Windows opens Microsoft Store

Windows may provide fake `python.exe` / `python3.exe` shortcuts called **App execution aliases**. Turn them off here:

```text
Settings > Apps > Advanced app settings > App execution aliases
```

Switch off:

```text
python.exe
python3.exe
```

Then run `build_exe.bat` again.

## Manual check

Open Command Prompt and test either of these:

```bat
py -3 --version
python --version
```

At least one should print Python 3.10 or newer.
