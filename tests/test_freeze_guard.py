import shutil
from pathlib import Path
import pytest

from src.config.freeze_guard import (
    FREEZE_LOCK_PATH,
    PROJECT_ROOT,
    FreezeViolationError,
    verify_freeze_integrity,
    write_freeze_lock,
)


def test_freeze_guard_passes_on_clean_v38b():
    assert FREEZE_LOCK_PATH.is_file(), "Thiếu tệp khóa config/v38b_freeze.lock"
    assert verify_freeze_integrity() is True


def test_freeze_guard_detects_modified_settings_and_allows_dev_override(tmp_path, monkeypatch):
    # Tạo bản sao tạm của các tệp lõi để không chạm vào mã nguồn thật
    temp_root = tmp_path / "repo"
    for rel in [
        "src/config/settings.py",
        "src/backtest/portfolio_engine.py",
    ]:
        dst = temp_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROJECT_ROOT / rel, dst)

    for rel_dir in ["src/strategies", "src/risk", "src/execution"]:
        shutil.copytree(PROJECT_ROOT / rel_dir, temp_root / rel_dir)

    lock_file = temp_root / "config" / "v38b_freeze.lock"
    write_freeze_lock(lock_path=lock_file, root=temp_root, version="3.8-B-FROZEN")
    assert verify_freeze_integrity(lock_path=lock_file, root=temp_root) is True

    # Giả lập sửa 1 tham số trong settings.py
    settings_copy = temp_root / "src" / "config" / "settings.py"
    settings_copy.write_text(settings_copy.read_text(encoding="utf-8") + "\n# TAMPERED\n", encoding="utf-8")

    monkeypatch.delenv("ALLOW_UNFROZEN_DEV", raising=False)
    with pytest.raises(FreezeViolationError):
        verify_freeze_integrity(lock_path=lock_file, root=temp_root)

    # Bật ALLOW_UNFROZEN_DEV=1 trong môi trường test -> cho phép vượt qua
    monkeypatch.setenv("ALLOW_UNFROZEN_DEV", "1")
    assert verify_freeze_integrity(lock_path=lock_file, root=temp_root) is True
