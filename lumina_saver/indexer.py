import os
import sqlite3
import random
import time
from contextlib import contextmanager
from pathlib import Path
from typing import List, Dict, Optional, Tuple, Any, Generator

class MediaIndexer:
    """SQLite-backed high-performance media scanner and random selector for 60k+ items."""

    def __init__(self, db_path: str, media_dirs: List[str], image_exts: List[str], video_exts: List[str]):
        self.db_path = db_path
        self.media_dirs = [os.path.abspath(d) for d in media_dirs]
        self.image_exts = set(ext.lower() for ext in image_exts)
        self.video_exts = set(ext.lower() for ext in video_exts)
        
        self._ensure_db_dir()
        self._init_db()
        
        self.history_stack: List[Dict[str, Any]] = []
        self.history_index: int = -1

    def _ensure_db_dir(self):
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)

    @contextmanager
    def get_connection(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def close(self):
        """Closes any background handles and releases database locks."""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            conn.close()
        except Exception:
            pass

    def _init_db(self):
        with self.get_connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS media_files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT UNIQUE NOT NULL,
                    folder_path TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    extension TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    mtime REAL NOT NULL,
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    dimension_scan_failed INTEGER NOT NULL DEFAULT 0,
                    date_taken TEXT,
                    last_shown REAL DEFAULT 0,
                    show_count INTEGER DEFAULT 0
                );
            """)
            # Migration check for existing DBs
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(media_files);").fetchall()]
            if "width" not in cols:
                conn.execute("ALTER TABLE media_files ADD COLUMN width INTEGER DEFAULT 0;")
            if "height" not in cols:
                conn.execute("ALTER TABLE media_files ADD COLUMN height INTEGER DEFAULT 0;")
            if "dimension_scan_failed" not in cols:
                conn.execute("ALTER TABLE media_files ADD COLUMN dimension_scan_failed INTEGER NOT NULL DEFAULT 0;")

            conn.execute("CREATE INDEX IF NOT EXISTS idx_folder ON media_files(folder_path);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_media_type ON media_files(media_type);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_last_shown ON media_files(last_shown);")
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_pending_dimensions ON media_files(id)
                WHERE media_type = 'image' AND width = 0 AND dimension_scan_failed = 0;
            """)

    def _batch_insert(self, files: List[Tuple[str, str, str, str, str, int, float, int, int]]):
        if not files:
            return
        with self.get_connection() as conn:
            conn.executemany("""
                INSERT INTO media_files (file_path, folder_path, file_name, media_type, extension, file_size, mtime, width, height)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    file_size=excluded.file_size,
                    mtime=excluded.mtime,
                    width=excluded.width,
                    height=excluded.height,
                    dimension_scan_failed=0
                WHERE media_files.file_size != excluded.file_size OR media_files.mtime != excluded.mtime;
            """, files)
            conn.commit()

    def scan_directories(
        self,
        progress_callback=None,
        inspect_dimensions: bool = False,
        excluded_subfolders: Optional[List[str]] = None,
        ignore_hidden_files: bool = True,
        ignore_hidden_folders: bool = True,
        include_subfolders: bool = True,
        is_cancelled=None,
        media_dirs: Optional[List[str]] = None,
    ) -> int:
        """Scan configured directories and sync the SQLite index."""
        from lumina_saver.exif_reader import ExifReader

        excluded_set = {name.strip().lower() for name in (excluded_subfolders or []) if name and name.strip()}

        found_files: List[Tuple[str, str, str, str, str, int, float, int, int]] = []
        start_time = time.time()
        count = 0
        batch_size = 500

        # Rows left in the cache after walking the library are candidates for removal.
        with self.get_connection() as conn:
            rows = conn.execute("SELECT id, file_path, file_size, mtime FROM media_files;")
            unseen = {row["file_path"]: row for row in rows}

        inaccessible = set()

        def record_walk_error(error):
            if not isinstance(error, FileNotFoundError) and error.filename:
                inaccessible.add(Path(error.filename))

        roots = self.media_dirs if media_dirs is None else [os.path.abspath(d) for d in media_dirs]
        for root_dir in roots:
            if is_cancelled and is_cancelled():
                return self.get_total_count()
            if not os.path.exists(root_dir):
                try:
                    os.makedirs(root_dir, exist_ok=True)
                    print(f"[Indexer] Created default directory: {root_dir}")
                except OSError as e:
                    record_walk_error(e)
                    print(f"[Indexer] Warning: Could not create or access directory {root_dir}: {e}")
                    continue

            print(f"[Indexer] Scanning: {root_dir}")
            for dirpath, dirnames, filenames in os.walk(root_dir, onerror=record_walk_error):
                if is_cancelled and is_cancelled():
                    return self.get_total_count()
                if not include_subfolders:
                    dirnames[:] = []
                else:
                    dirnames[:] = [
                        d for d in dirnames
                        if not (ignore_hidden_folders and d.startswith("."))
                        and d.lower() not in excluded_set
                    ]

                for fname in filenames:
                    if is_cancelled and is_cancelled():
                        return self.get_total_count()
                    if ignore_hidden_files and fname.startswith("."):
                        continue
                    ext = os.path.splitext(fname)[1].lower()
                    media_type = None
                    if ext in self.image_exts:
                        media_type = "image"
                    elif ext in self.video_exts:
                        media_type = "video"

                    fname_lower = fname.lower()
                    dirpath_lower = dirpath.lower()
                    if any(t in fname_lower or t in dirpath_lower for t in ["thumbnail", "_thumb.", ".thumb", "thumbs.db", "albumart", ".cache"]):
                        continue

                    if media_type:
                        full_path = os.path.join(dirpath, fname)
                        try:
                            st = os.stat(full_path)
                            size, mtime = st.st_size, st.st_mtime

                            # Fast incremental check: if file size & mtime match cache, skip image header parse
                            cached = unseen.pop(full_path, None)
                            if cached is not None and cached["file_size"] == size and cached["mtime"] == mtime:
                                count += 1
                                continue

                            w, h = 0, 0
                            # Only open image if deep dimension inspection is explicitly requested
                            if inspect_dimensions and media_type == "image":
                                w, h = ExifReader.get_image_dimensions(full_path)

                            found_files.append((
                                full_path,
                                dirpath,
                                fname,
                                media_type,
                                ext,
                                size,
                                mtime,
                                w,
                                h
                            ))
                            count += 1

                            if len(found_files) >= batch_size:
                                self._batch_insert(found_files)
                                found_files.clear()
                                if progress_callback:
                                    progress_callback(count)

                        except OSError as error:
                            record_walk_error(error)

        if is_cancelled and is_cancelled():
            return self.get_total_count()

        # Final batch insert
        if found_files:
            self._batch_insert(found_files)
            found_files.clear()

        print(f"[Indexer] Scan finished: {count} media files processed in {time.time() - start_time:.2f}s")
        
        self._purge_stale_files(unseen, inaccessible)
        return self.get_total_count()

    def update_media_dimensions(self, media_id: int, width: int, height: int):
        """Updates photo dimensions in SQLite when decoded or inspected."""
        if not media_id or (width <= 0 and height <= 0):
            return
        try:
            with self.get_connection() as conn:
                conn.execute(
                    "UPDATE media_files SET width = ?, height = ?, dimension_scan_failed = 0 WHERE id = ?;",
                    (width, height, media_id),
                )
                conn.commit()
        except Exception:
            pass

    def populate_unindexed_dimensions(self, batch_size: int = 50) -> int:
        """Inspect a batch of pending images and return the number attempted."""
        from lumina_saver.exif_reader import ExifReader
        with self.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, file_path, file_size, mtime FROM media_files
                WHERE media_type = 'image' AND width = 0 AND dimension_scan_failed = 0
                ORDER BY id LIMIT ?;
                """,
                (batch_size,)
            ).fetchall()
            if not rows:
                return 0

            updates = []
            for row in rows:
                w, h = ExifReader.get_image_dimensions(row["file_path"])
                failed = w <= 0 or h <= 0
                updates.append((0 if failed else w, 0 if failed else h, failed,
                                row["id"], row["file_size"], row["mtime"]))

            conn.executemany("""
                UPDATE media_files SET width = ?, height = ?, dimension_scan_failed = ?
                WHERE id = ? AND file_size = ? AND mtime = ? AND width = 0;
            """, updates)
            return len(rows)

    def _purge_stale_files(self, unseen, inaccessible):
        # Keep cached rows under paths that could not be read during this scan.
        stale = [
            (row["id"], row["file_size"], row["mtime"])
            for path, row in unseen.items()
            if not any(Path(path).is_relative_to(blocked) for blocked in inaccessible)
        ]
        if stale:
            with self.get_connection() as conn:
                deleted = conn.executemany(
                    "DELETE FROM media_files WHERE id = ? AND file_size = ? AND mtime = ?;", stale
                ).rowcount
            print(f"[Indexer] Purged {deleted} files no longer in the library.")

    @staticmethod
    def _resolve_orientation(orientation: str, monitor_width: int = 0, monitor_height: int = 0) -> str:
        mode = (orientation or "all").strip().lower()
        if mode == "match_monitor" and monitor_width > 0 and monitor_height > 0:
            return "landscape" if monitor_width >= monitor_height else "portrait"
        return mode

    def _build_filter_sql(
        self,
        min_res: str = "none",
        orientation: str = "all",
        skip_folder: Optional[str] = None,
        min_aspect_ratio: float = 0.0,
        max_aspect_ratio: float = 0.0,
        monitor_width: int = 0,
        monitor_height: int = 0,
        images_only: bool = False,
    ) -> Tuple[str, List[Any]]:
        where_clauses = []
        params: List[Any] = []

        if skip_folder:
            where_clauses.append("folder_path != ?")
            params.append(skip_folder)

        if images_only:
            where_clauses.append("media_type = 'image'")

        # Resolution filtering
        if min_res == "720p":
            where_clauses.append("(width >= 1280 OR height >= 1280 OR width = 0 OR media_type = 'video')")
        elif min_res == "1080p":
            where_clauses.append("(width >= 1920 OR height >= 1920 OR width = 0 OR media_type = 'video')")
        elif min_res == "4k":
            where_clauses.append("(width >= 3840 OR height >= 3840 OR width = 0 OR media_type = 'video')")

        # Orientation / aspect ratio filtering (matches RPS 5 FilterSqlBuilder)
        mode = self._resolve_orientation(orientation, monitor_width, monitor_height)
        if mode == "landscape":
            where_clauses.append("((width > height AND width > 0) OR width = 0 OR (media_type = 'video' AND (width > height OR width = 0)))")
        elif mode == "portrait":
            where_clauses.append("((height > width AND width > 0) OR width = 0 OR (media_type = 'video' AND (height > width OR width = 0)))")
        elif mode == "square":
            where_clauses.append("((width = height AND width > 0) OR width = 0 OR (media_type = 'video' AND (width = height OR width = 0)))")
        elif mode == "custom_ratio":
            ratio_parts = []
            if min_aspect_ratio > 0:
                ratio_parts.append("(CAST(width AS REAL) / height >= ?)")
                params.append(float(min_aspect_ratio))
            if max_aspect_ratio > 0:
                ratio_parts.append("(CAST(width AS REAL) / height <= ?)")
                params.append(float(max_aspect_ratio))
            if ratio_parts:
                inner = " AND ".join(ratio_parts)
                where_clauses.append(f"((width > 0 AND height > 0 AND {inner}) OR width = 0 OR (media_type = 'video' AND width = 0))")

        where_str = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
        return where_str, params

    def get_index_stats(self) -> Dict[str, int]:
        """Returns live media library counts for the Settings UI status pill."""
        with self.get_connection() as conn:
            row = conn.execute("""
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN width > 0 OR media_type = 'video' THEN 1 ELSE 0 END) AS indexed,
                    SUM(CASE WHEN media_type = 'image' THEN 1 ELSE 0 END) AS images,
                    SUM(CASE WHEN media_type = 'video' THEN 1 ELSE 0 END) AS videos
                FROM media_files;
            """).fetchone()
            if not row:
                return {"total": 0, "indexed": 0, "images": 0, "videos": 0}
            return {
                "total": int(row["total"] or 0),
                "indexed": int(row["indexed"] or 0),
                "images": int(row["images"] or 0),
                "videos": int(row["videos"] or 0),
            }

    def get_total_count(
        self,
        min_res: str = "none",
        orientation: str = "all",
        min_aspect_ratio: float = 0.0,
        max_aspect_ratio: float = 0.0,
        monitor_width: int = 0,
        monitor_height: int = 0,
        images_only: bool = False,
    ) -> int:
        where_str, params = self._build_filter_sql(
            min_res=min_res,
            orientation=orientation,
            min_aspect_ratio=min_aspect_ratio,
            max_aspect_ratio=max_aspect_ratio,
            monitor_width=monitor_width,
            monitor_height=monitor_height,
            images_only=images_only,
        )
        with self.get_connection() as conn:
            res = conn.execute(f"SELECT COUNT(*) as total FROM media_files{where_str};", params).fetchone()
            return res["total"] if res else 0

    def get_next_media(
        self,
        min_res: str = "none",
        orientation: str = "all",
        display_order: str = "random",
        last_id: int = 0,
        skip_folder: Optional[str] = None,
        min_aspect_ratio: float = 0.0,
        max_aspect_ratio: float = 0.0,
        monitor_width: int = 0,
        monitor_height: int = 0,
        images_only: bool = False,
        sort_by: str = "id",
    ) -> Optional[Dict[str, Any]]:
        """Returns next media file matching filters, handling random or sequential resume order."""
        from lumina_saver.exif_reader import ExifReader

        total = self.get_total_count(
            min_res=min_res,
            orientation=orientation,
            min_aspect_ratio=min_aspect_ratio,
            max_aspect_ratio=max_aspect_ratio,
            monitor_width=monitor_width,
            monitor_height=monitor_height,
            images_only=images_only,
        )
        if total == 0:
            return None

        # Check if navigating forward in history stack
        previous = self._navigate_history(range(self.history_index + 1, len(self.history_stack)))
        if previous is not None:
            return previous

        effective_orient = self._resolve_orientation(orientation, monitor_width, monitor_height)

        def matches_filters(cand: Dict[str, Any]) -> bool:
            w, h = cand.get("width", 0), cand.get("height", 0)
            mtype = cand.get("media_type", "image")
            if images_only and mtype != "image":
                return False
            if w > 0 and h > 0:
                if effective_orient == "landscape" and w <= h:
                    return False
                if effective_orient == "portrait" and h <= w:
                    return False
                if effective_orient == "square" and w != h:
                    return False
                if effective_orient == "custom_ratio":
                    ar = w / h
                    if min_aspect_ratio > 0 and ar < min_aspect_ratio:
                        return False
                    if max_aspect_ratio > 0 and ar > max_aspect_ratio:
                        return False
            if mtype == "image":
                max_d = max(w, h)
                if min_res == "720p" and max_d > 0 and max_d < 1280:
                    return False
                if min_res == "1080p" and max_d > 0 and max_d < 1920:
                    return False
                if min_res == "4k" and max_d > 0 and max_d < 3840:
                    return False
            return True

        def inspect_candidate(cand: Dict[str, Any], conn) -> bool:
            if (cand.get("media_type") == "image" and cand.get("width", 0) <= 0
                    and not cand.get("dimension_scan_failed")):
                w, h = ExifReader.get_image_dimensions(cand["file_path"])
                if w > 0 and h > 0:
                    cand["width"] = w
                    cand["height"] = h
                    try:
                        conn.execute("UPDATE media_files SET width = ?, height = ? WHERE id = ?", (w, h, cand["id"]))
                        conn.commit()
                    except Exception:
                        pass
            return matches_filters(cand)

        where_str, params = self._build_filter_sql(
            min_res=min_res,
            orientation=orientation,
            skip_folder=skip_folder,
            min_aspect_ratio=min_aspect_ratio,
            max_aspect_ratio=max_aspect_ratio,
            monitor_width=monitor_width,
            monitor_height=monitor_height,
            images_only=images_only,
        )
        selected = None

        sort_key = (sort_by or "id").strip().lower()
        order_clauses = {
            "path": ("file_path ASC, id ASC", "file_path", ">"),
            "modified": ("mtime DESC, id ASC", "mtime", "<"),
            "size": ("file_size DESC, id ASC", "file_size", "<"),
            "id": ("id ASC", "id", ">"),
        }
        order_sql, sort_col, sort_op = order_clauses.get(sort_key, order_clauses["id"])

        with self.get_connection() as conn:
            if display_order == "sequential":
                current_last_id = last_id
                max_attempts = 100
                for _ in range(max_attempts):
                    row = None
                    if sort_col == "id":
                        seq_where = where_str + (" AND " if where_str else " WHERE ") + "id > ?"
                        seq_params = params + [current_last_id]
                        row = conn.execute(
                            f"SELECT * FROM media_files{seq_where} ORDER BY {order_sql} LIMIT 1;",
                            seq_params,
                        ).fetchone()
                    elif current_last_id > 0:
                        anchor = conn.execute(
                            f"SELECT {sort_col}, id FROM media_files WHERE id = ?;",
                            (current_last_id,),
                        ).fetchone()
                        if anchor is not None:
                            anchor_val = anchor[sort_col]
                            seq_clause = f"({sort_col} {sort_op} ? OR ({sort_col} = ? AND id > ?))"
                            seq_where = where_str + (" AND " if where_str else " WHERE ") + seq_clause
                            seq_params = params + [anchor_val, anchor_val, current_last_id]
                            row = conn.execute(
                                f"SELECT * FROM media_files{seq_where} ORDER BY {order_sql} LIMIT 1;",
                                seq_params,
                            ).fetchone()

                    if not row:
                        # Wrap around to beginning of collection
                        row = conn.execute(
                            f"SELECT * FROM media_files{where_str} ORDER BY {order_sql} LIMIT 1;",
                            params,
                        ).fetchone()

                    if not row:
                        break

                    cand = dict(row)
                    if inspect_candidate(cand, conn):
                        selected = cand
                        break
                    else:
                        current_last_id = cand["id"]
            else:
                # Random / Least recently shown mode
                max_batches = 5
                for _ in range(max_batches):
                    query = f"SELECT * FROM media_files{where_str} ORDER BY last_shown ASC, RANDOM() LIMIT 50;"
                    rows = conn.execute(query, params).fetchall()
                    if not rows and skip_folder:
                        fallback_where, fallback_params = self._build_filter_sql(
                            min_res=min_res,
                            orientation=orientation,
                            min_aspect_ratio=min_aspect_ratio,
                            max_aspect_ratio=max_aspect_ratio,
                            monitor_width=monitor_width,
                            monitor_height=monitor_height,
                            images_only=images_only,
                        )
                        rows = conn.execute(
                            f"SELECT * FROM media_files{fallback_where} ORDER BY RANDOM() LIMIT 20;",
                            fallback_params,
                        ).fetchall()

                    if not rows:
                        break

                    cand_list = [dict(r) for r in rows]
                    random.shuffle(cand_list)
                    for cand in cand_list:
                        if inspect_candidate(cand, conn):
                            selected = cand
                            break

                    if selected:
                        break

            if not selected:
                return None

            # Update last_shown and show_count
            now = time.time()
            conn.execute("UPDATE media_files SET last_shown = ?, show_count = show_count + 1 WHERE id = ?", (now, selected["id"]))
            conn.commit()

        # Counter calculation that cleanly wraps from 1 to total
        seq_idx = ((self.history_index + 1) % total) + 1
        selected["total_count"] = total
        selected["display_index"] = seq_idx

        # Append to history stack
        self.history_stack.append(selected)
        self.history_index = len(self.history_stack) - 1

        if len(self.history_stack) > 500:
            self.history_stack.pop(0)
            self.history_index -= 1

        return selected

    def get_previous_media(self) -> Optional[Dict[str, Any]]:
        """Navigate backwards in the history stack."""
        return self._navigate_history(range(max(0, self.history_index - 1), -1, -1))

    def _navigate_history(self, positions: range) -> Optional[Dict[str, Any]]:
        if not positions or not self.history_stack:
            return None
        with self.get_connection() as conn:
            for position in positions:
                media = self.history_stack[position]
                if conn.execute("SELECT 1 FROM media_files WHERE id = ?;", (media["id"],)).fetchone():
                    self.history_index = position
                    return media
        return None
