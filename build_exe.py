import os
import sys
import subprocess


def build():
    print("==================================================")
    print("   Compilando o NexPDF para Executável (.exe)     ")
    print("==================================================")

    py_cmd = sys.executable

    excluded_modules = [
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "PySide6.QtCharts",
        "PySide6.QtBluetooth",
        "PySide6.QtPositioning",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "tkinter",
        "torch",
        "pandas",
        "numpy",
        "matplotlib",
        "scipy",
    ]

    cmd = [
        py_cmd, "-m", "PyInstaller",
        "--noconsole",
        "--onefile",
        "--name=NexPDF",
        "--icon=icon/icon.png",
        "--add-data=icon/icon.png;icon",
        "--collect-data=qfluentwidgets",
        "--clean",
        "-y",
    ]

    for mod in excluded_modules:
        cmd.extend(["--exclude-module", mod])

    cmd.append("app.py")

    print(f"Executando comando: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=False)

    if result.returncode == 0:
        exe_path = os.path.abspath(os.path.join("dist", "NexPDF.exe"))
        print("\n==================================================")
        print(" SUCCESS! Executável gerado com sucesso!")
        print(f" Caminho do arquivo: {exe_path}")
        print("==================================================")
    else:
        print("\n==================================================")
        print(" FAILED: Ocorreu um erro durante a compilação.")
        print("==================================================")


if __name__ == "__main__":
    build()
