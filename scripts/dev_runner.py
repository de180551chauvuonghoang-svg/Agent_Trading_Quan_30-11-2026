"""
Live-Reload Runner cho Backend & Paper Trading Bot (src.main_paper).
Tự động theo dõi toàn bộ tệp .py trong thư mục src/ và khởi động lại bot ngay lập tức
khi phát hiện code thay đổi, không cần tắt mở lại file .bat thủ công.
"""

import os
import sys
import time
import signal
import subprocess
from pathlib import Path
from typing import Dict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"


def get_py_mtimes() -> Dict[Path, float]:
    """Quét thời gian chỉnh sửa (mtime) của toàn bộ tệp .py trong src/."""
    mtimes: Dict[Path, float] = {}
    for p in SRC_DIR.rglob("*.py"):
        try:
            mtimes[p] = p.stat().st_mtime
        except OSError:
            pass
    return mtimes


def start_bot_process() -> subprocess.Popen:
    """Khởi chạy tiến trình chính src.main_paper."""
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    return subprocess.Popen(
        [sys.executable, "-m", "src.main_paper"],
        cwd=str(PROJECT_ROOT),
        env=env,
    )


def stop_bot_process(proc: subprocess.Popen):
    """Dừng tiến trình bot an toàn trước khi khởi động lại."""
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def main():
    print("=====================================================================")
    print("  [HOT-RELOAD] Đang khởi động Bot + FastAPI Backend (Auto-Reload)")
    print(f"  Theo dõi thay đổi code tại: {SRC_DIR}")
    print("=====================================================================")

    last_mtimes = get_py_mtimes()
    proc = start_bot_process()

    try:
        while True:
            time.sleep(1.0)
            current_mtimes = get_py_mtimes()

            changed_files = [
                p for p, mtime in current_mtimes.items()
                if p not in last_mtimes or last_mtimes[p] != mtime
            ]
            deleted_files = [p for p in last_mtimes if p not in current_mtimes]

            if changed_files or deleted_files:
                changed_names = [p.name for p in (changed_files + deleted_files)]
                print(
                    f"\n🔄 [HOT-RELOAD] Phát hiện thay đổi ở {', '.join(changed_names)} "
                    "-> Đang khởi động lại Bot & Backend..."
                )
                stop_bot_process(proc)
                last_mtimes = current_mtimes
                proc = start_bot_process()
            elif proc.poll() is not None:
                # Nếu tiến trình tự thoát với lỗi, chờ người dùng sửa code rồi tự chạy lại
                print(
                    f"\n⚠️ [HOT-RELOAD] Tiến trình dừng với mã thoát {proc.returncode}. "
                    "Đang chờ bạn sửa code để tự động khởi động lại..."
                )
                while True:
                    time.sleep(1.0)
                    new_mtimes = get_py_mtimes()
                    if new_mtimes != current_mtimes:
                        last_mtimes = new_mtimes
                        print("\n🔄 [HOT-RELOAD] Đã sửa code -> Đang khởi động lại...")
                        proc = start_bot_process()
                        break

    except KeyboardInterrupt:
        print("\n🛑 [HOT-RELOAD] Đang dừng Bot & Backend...")
        stop_bot_process(proc)
        print("Đã thoát sạch sẽ.")


if __name__ == "__main__":
    main()
