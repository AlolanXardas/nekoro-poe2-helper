"""Builds the download: dist/Nekoro-PoE2-Helper-<version>.zip

The zip holds the program as plain .py files and the official embeddable Python from python.org (signed by the
Python Software Foundation) with tkinter added from this computer's Python of the same version. No program .exe
is made: self-made executables that listen to the keyboard and read the clipboard get flagged by antivirus
programs, while the signed pythonw.exe running readable scripts does not.

Run with the same Python version the zip should carry: python tools/build_release.py
"""
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro import __version__  # noqa: E402

NAME = "Nekoro PoE2 Helper"
BUILD = os.path.join(ROOT, "build")
DIST = os.path.join(ROOT, "dist")
PY = "{0}.{1}.{2}".format(*sys.version_info[:3])
TAG = "{0}{1}".format(*sys.version_info[:2])
EMBED_URL = f"https://www.python.org/ftp/python/{PY}/python-{PY}-embed-amd64.zip"
APP_FILES = ["Nekoro PoE2 Helper.pyw", "LICENSE", "README.md", "Install.cmd", "Uninstall.cmd"]


def download(url, path):
    if not os.path.exists(path):
        print("download", url)
        with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as f:
            shutil.copyfileobj(r, f)
    return path


def signer(path):
    """Authenticode signer of a file, through PowerShell; empty when unsigned or invalid."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"$s = Get-AuthenticodeSignature -LiteralPath '{path}'; "
                          "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject }"],
                         capture_output=True, text=True)
    return out.stdout.strip()


def main():
    shutil.rmtree(os.path.join(BUILD, NAME), ignore_errors=True)
    os.makedirs(BUILD, exist_ok=True)
    os.makedirs(DIST, exist_ok=True)
    app = os.path.join(BUILD, NAME)
    runtime = os.path.join(app, "runtime")

    # 1. official embeddable Python
    embed = download(EMBED_URL, os.path.join(BUILD, f"python-{PY}-embed-amd64.zip"))
    with zipfile.ZipFile(embed) as z:
        z.extractall(runtime)
    who = signer(os.path.join(runtime, "pythonw.exe"))
    if "Python Software Foundation" not in who:
        sys.exit(f"pythonw.exe is not signed by the Python Software Foundation: {who!r}")
    print("signed by:", who)

    # 2. tkinter (the embeddable package has none): module, _tkinter, Tcl/Tk DLLs and libraries
    base = sys.base_prefix
    shutil.copytree(os.path.join(base, "Lib", "tkinter"), os.path.join(runtime, "Lib", "tkinter"),
                    ignore=shutil.ignore_patterns("__pycache__", "test"))
    for name in os.listdir(os.path.join(base, "DLLs")):
        low = name.lower()
        if low in ("_tkinter.pyd", "zlib1.dll") or (low.startswith(("tcl", "tk")) and low.endswith(".dll")):
            shutil.copy2(os.path.join(base, "DLLs", name), runtime)
    shutil.copytree(os.path.join(base, "tcl"), os.path.join(runtime, "tcl"),
                    ignore=shutil.ignore_patterns("*.lib", "*.sh", "nmake", "include"))
    pth = os.path.join(runtime, f"python{TAG}._pth")
    with open(pth, "a", encoding="utf-8") as f:
        f.write("Lib\n..\n")  # tkinter, and the program's own folder (nekoro package)

    # 3. the program
    for name in APP_FILES:
        shutil.copy2(os.path.join(ROOT, name), app)
    shutil.copytree(os.path.join(ROOT, "nekoro"), os.path.join(app, "nekoro"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(app, "assets"))

    # 4. check that the packed Python can start tkinter and load the program
    check = subprocess.run([os.path.join(runtime, "python.exe"), "-c",
                            "import tkinter, nekoro.ui; r = tkinter.Tk(); r.withdraw(); "
                            "print('Tk', tkinter.TkVersion); r.destroy()"],
                           cwd=app, capture_output=True, text=True)
    print(check.stdout.strip(), check.stderr.strip()[-500:])
    if check.returncode:
        sys.exit("the packed Python could not start tkinter")

    # 5. zip
    out = os.path.join(DIST, f"Nekoro-PoE2-Helper-{__version__}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for folder, _, files in os.walk(app):
            if "__pycache__" in folder:
                continue
            for name in files:
                path = os.path.join(folder, name)
                z.write(path, os.path.relpath(path, BUILD))
    digest = hashlib.sha256(open(out, "rb").read()).hexdigest()
    print(f"{out}\n{os.path.getsize(out) / 1e6:.1f} MB, SHA-256 {digest}")


if __name__ == "__main__":
    main()
