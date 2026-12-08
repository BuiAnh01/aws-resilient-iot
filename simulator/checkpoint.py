import sqlite3
from contextlib import closing
from pathlib import Path

UINT64_MAX = (1 << 64) - 1


class Checkpoint:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS sequence (
                    namespace TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    next_seq TEXT NOT NULL,
                    PRIMARY KEY (namespace, device_id)
                )
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.execute("PRAGMA synchronous = FULL")
        return db

    def reserve(self, namespace: str, device_id: str, first_seq: int) -> str:
        with closing(self._connect()) as db, db:
            # Khóa giao dịch để hai tiến trình không thể cùng lấy một seq.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT next_seq FROM sequence WHERE namespace = ? AND device_id = ?",
                (namespace, device_id),
            ).fetchone()
            seq = max(int(row[0]), first_seq) if row else first_seq
            if not 0 <= seq <= UINT64_MAX:
                raise OverflowError(f"Sequence exhausted for {device_id}")

            # TEXT giữ đúng uint64 và mốc đã cạn số, vượt INTEGER có dấu của SQLite.
            db.execute(
                "INSERT INTO sequence VALUES (?, ?, ?) "
                "ON CONFLICT(namespace, device_id) DO UPDATE SET next_seq = excluded.next_seq",
                (namespace, device_id, str(seq + 1)),
            )
        # Khi mất điện hoặc ACK thất lạc, lượt sau vẫn cấp số mới.
        return str(seq)
