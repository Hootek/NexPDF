import os
import sys
import subprocess

def build():
    print("==================================================")
    print(" Compilando o Extrator de PDF para Executável .exe ")
    print("==================================================")

    py_cmd = sys.executable

    cmd = [
        py_cmd, "-m", "PyInstaller",
        "--noconsole",
        "--onefile",
        "--name=PDF_Extractor",
        "--icon=icon.ico",
        "--add-data=icon.ico;.",
        "--collect-data=tkinterdnd2",
        "--clean",
        "app.py"
    ]

    print(f"Executando comando: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=False)

    if result.returncode == 0:
        exe_path = os.path.abspath(os.path.join("dist", "PDF_Extractor.exe"))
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
