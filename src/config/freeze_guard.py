import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.core.logging import logger

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FREEZE_LOCK_PATH = PROJECT_ROOT / "config" / "v38b_freeze.lock"

CORE_FREEZE_FILES = [
    "src/config/settings.py",
    "src/backtest/portfolio_engine.py",
]
CORE_FREEZE_DIRS = [
    "src/strategies",
    "src/risk",
    "src/execution",
]


class FreezeViolationError(RuntimeError):
    """Ngoại lệ phát sinh khi mã nguồn lõi Alpha v3.8-B bị chỉnh sửa trái phép so với v38b_freeze.lock."""


def compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_core_hashes(root: Path = PROJECT_ROOT) -> Dict[str, str]:
    targets: List[Path] = []
    for rel in CORE_FREEZE_FILES:
        p = root / rel
        if p.is_file():
            targets.append(p)
    for rel_dir in CORE_FREEZE_DIRS:
        d = root / rel_dir
        if d.is_dir():
            for p in sorted(d.rglob("*.py")):
                targets.append(p)

    hashes: Dict[str, str] = {}
    for p in sorted(set(targets)):
        rel_posix = p.relative_to(root).as_posix()
        hashes[rel_posix] = compute_file_sha256(p)
    return hashes


def write_freeze_lock(
    lock_path: Path = FREEZE_LOCK_PATH,
    root: Path = PROJECT_ROOT,
    version: str = "3.8-B-FROZEN",
) -> Dict[str, Any]:
    hashes = collect_core_hashes(root=root)
    payload = {
        "version": version,
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "file_count": len(hashes),
        "files": hashes,
    }
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return payload


def verify_freeze_integrity(
    lock_path: Path = FREEZE_LOCK_PATH,
    root: Path = PROJECT_ROOT,
    raise_on_violation: bool = True,
) -> bool:
    """
    Kiểm tra toàn vẹn SHA-256 của mã nguồn lõi Alpha v3.8-B.
    Nếu ALLOW_UNFROZEN_DEV=1, bỏ qua chặn cứng (chỉ dùng trong môi trường test).
    """
    if os.getenv("ALLOW_UNFROZEN_DEV", "0") == "1":
        logger.warning("[FREEZE GUARD] ALLOW_UNFROZEN_DEV=1 đang bật — bỏ qua khóa toàn vẹn Alpha v3.8-B (chế độ test).")
        return True

    if not lock_path.is_file():
        msg = f"KHÔNG TÌM THẤY TỆP KHÓA TOÀN VẸN: {lock_path}"
        logger.critical(f"\033[91m[FREEZE VIOLATION] {msg}\033[0m")
        if raise_on_violation:
            raise FreezeViolationError(msg)
        return False

    with open(lock_path, "r", encoding="utf-8") as f:
        lock_data = json.load(f)

    expected_files: Dict[str, str] = lock_data.get("files", {})
    violations: List[str] = []

    for rel_posix, expected_hash in expected_files.items():
        target = root / rel_posix
        if not target.is_file():
            violations.append(f"MISSING: {rel_posix}")
            continue
        actual_hash = compute_file_sha256(target)
        if actual_hash != expected_hash:
            violations.append(f"MODIFIED: {rel_posix} (expected {expected_hash[:12]}..., got {actual_hash[:12]}...)")

    if violations:
        detail = "; ".join(violations)
        msg = (
            f"PHÁT HIỆN THAY ĐỔI TRÁI PHÉP TRÊN MÃ NGUỒN ĐÓNG BĂNG ({lock_data.get('version', 'UNKNOWN')}): {detail}. "
            "Chặn khởi chạy giao dịch thật! Đặt ALLOW_UNFROZEN_DEV=1 nếu đang chạy thử nghiệm."
        )
        logger.critical(f"\033[91m[FREEZE VIOLATION] {msg}\033[0m")
        if raise_on_violation:
            raise FreezeViolationError(msg)
        return False

    logger.info(f"🔒 [FREEZE GUARD] Xác thực toàn vẹn {lock_data.get('version')} thành công ({len(expected_files)} tệp lõi).")
    return True
