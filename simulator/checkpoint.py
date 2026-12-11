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
            # Lock the transaction so two processes never take the same seq.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT next_seq FROM sequence WHERE namespace = ? AND device_id = ?",
                (namespace, device_id),
            ).fetchone()
            seq = max(int(row[0]), first_seq) if row else first_seq
            if not 0 <= seq <= UINT64_MAX:
                raise OverflowError(f"Sequence exhausted for {device_id}")

            # TEXT holds the full uint64 range; SQLite INTEGER is signed 64-bit.
            db.execute(
                "INSERT INTO sequence VALUES (?, ?, ?) "
                "ON CONFLICT(namespace, device_id) DO UPDATE SET next_seq = excluded.next_seq",
                (namespace, device_id, str(seq + 1)),
            )
        # Saved before use, so after a crash or lost ACK the next run still gets a new number.
        return str(seq)
