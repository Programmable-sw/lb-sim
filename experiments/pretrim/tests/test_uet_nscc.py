import subprocess
from pathlib import Path


def test_sender_qa_and_seven_hardware_levels(tmp_path):
    root = Path(__file__).resolve().parents[1]
    exe = tmp_path / "uet-nscc-test"
    subprocess.run(["g++", "-std=c++17", "-I", str(root / "src"),
                    str(root / "tests/test_uet_nscc.cpp"), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
