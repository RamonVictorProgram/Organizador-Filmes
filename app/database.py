from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from app.config import MAX_SQLITE_INT, STATIC_DIR


class MovieRepository:
    def __init__(self, db_path: Path) -> None:
        resolved_path = Path(db_path).resolve()
        public_dir = STATIC_DIR.resolve()
        if resolved_path == public_dir or resolved_path.is_relative_to(public_dir):
            raise ValueError("O banco de dados não pode ficar dentro de pastas públicas.")
        self.db_path = resolved_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _validate_movie_id(movie_id: int) -> int:
        if (
            isinstance(movie_id, bool)
            or not isinstance(movie_id, int)
            or movie_id < 1
            or movie_id > MAX_SQLITE_INT
        ):
            raise ValueError("ID do filme inválido.")
        return movie_id

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "title": str(row["title"]),
            "rating": float(row["rating"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS movies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL CHECK(length(trim(title)) >= 1 AND length(title) <= 120),
                    rating REAL NOT NULL CHECK(rating >= 0.0 AND rating <= 100.0),
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                """
            )

    def list_movies(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, rating, created_at, updated_at FROM movies ORDER BY rating DESC, id DESC;"
            ).fetchall()
            return [self._row_to_dict(row) for row in rows]

    def get_movie(self, movie_id: int) -> dict[str, Any] | None:
        validated_id = self._validate_movie_id(movie_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, rating, created_at, updated_at FROM movies WHERE id = ?;",
                (validated_id,),
            ).fetchone()
            return self._row_to_dict(row) if row is not None else None

    def create_movie(self, title: str, rating: float) -> dict[str, Any]:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO movies (title, rating) VALUES (?, ?);",
                (title, rating),
            )
            new_id = cursor.lastrowid
            if new_id is None:
                raise sqlite3.OperationalError("Falha ao recuperar o ID do filme inserido.")
            row = conn.execute(
                "SELECT id, title, rating, created_at, updated_at FROM movies WHERE id = ?;",
                (int(new_id),),
            ).fetchone()
            if row is None:
                raise sqlite3.OperationalError("Registro recém-inserido não encontrado.")
            return self._row_to_dict(row)

    def update_rating(self, movie_id: int, rating: float) -> dict[str, Any] | None:
        validated_id = self._validate_movie_id(movie_id)
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE movies SET rating = ?, updated_at = datetime('now') WHERE id = ?;",
                (rating, validated_id),
            )
            if cursor.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT id, title, rating, created_at, updated_at FROM movies WHERE id = ?;",
                (validated_id,),
            ).fetchone()
            return self._row_to_dict(row) if row is not None else None

    def delete_movie(self, movie_id: int) -> bool:
        validated_id = self._validate_movie_id(movie_id)
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM movies WHERE id = ?;",
                (validated_id,),
            )
            return cursor.rowcount > 0
