"""
Phoenix v3 上下文存储层
提供持久化的上下文读写能力，支持JSON文件存储 + 内存缓存
"""
import json
import time
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional
from config.settings import STORAGE_DIR
from utils.logger import PhoenixLogger

logger = PhoenixLogger.get_logger("storage")


class ContextStore:
    """
    上下文持久化存储

    功能：
    - save/load: 存储和加载上下文
    - query: 按标签/时间范围查询
    - export/import: 导出导入备份
    - stats: 存储统计

    线程安全，读写锁保护
    """

    def __init__(self, storage_dir: Optional[Path] = None):
        self.storage_dir = Path(storage_dir or STORAGE_DIR)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._data_file = self.storage_dir / "context_data.json"
        self._index_file = self.storage_dir / "context_index.json"
        self._lock = threading.RLock()
        self._cache: Dict[str, dict] = {}  # 内存缓存
        self._index: Dict[str, dict] = {}  # 索引（key → metadata）

        # 启动时加载
        self._load()

    # ================================================================
    # CRUD 操作
    # ================================================================

    def save(self, key: str, value: Any, tags: Optional[List[str]] = None,
             ttl: Optional[int] = None) -> bool:
        """保存上下文条目"""
        with self._lock:
            entry = {
                "value": value,
                "timestamp": time.time(),
                "tags": tags or [],
                "ttl": ttl,
            }
            self._cache[key] = entry
            self._index[key] = {
                "timestamp": entry["timestamp"],
                "tags": entry["tags"],
                "size": len(json.dumps(value, ensure_ascii=False)),
            }
            self._save()
            return True

    def load(self, key: str) -> Optional[Any]:
        """加载上下文条目"""
        with self._lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            # 检查TTL
            if entry.get("ttl") and (time.time() - entry["timestamp"]) > entry["ttl"]:
                self.delete(key)
                return None
            return entry.get("value")

    def delete(self, key: str) -> bool:
        """删除上下文条目"""
        with self._lock:
            if key in self._cache:
                del self._cache[key]
                self._index.pop(key, None)
                self._save()
                return True
            return False

    def exists(self, key: str) -> bool:
        """检查条目是否存在"""
        return key in self._cache

    # ================================================================
    # 查询操作
    # ================================================================

    def query(self, tags: Optional[List[str]] = None,
              time_range: Optional[tuple] = None,
              limit: int = 50) -> List[Dict[str, Any]]:
        """按条件查询上下文"""
        with self._lock:
            results = []
            for key, entry in self._cache.items():
                # 标签过滤
                if tags and not any(t in entry.get("tags", []) for t in tags):
                    continue
                # 时间范围过滤
                if time_range:
                    t_min, t_max = time_range
                    if not (t_min <= entry["timestamp"] <= t_max):
                        continue
                results.append({"key": key, **entry})
                if len(results) >= limit:
                    break
            return results

    def list_keys(self) -> List[str]:
        """列出所有键"""
        return list(self._cache.keys())

    def search(self, keyword: str, limit: int = 20) -> List[Dict[str, Any]]:
        """全文搜索"""
        with self._lock:
            results = []
            keyword_lower = keyword.lower()
            for key, entry in self._cache.items():
                # 搜索key + value
                if keyword_lower in key.lower() or keyword_lower in json.dumps(entry.get("value", ""), ensure_ascii=False).lower():
                    results.append({
                        "key": key,
                        "summary": str(entry.get("value", ""))[:200],
                        "timestamp": entry["timestamp"],
                        "tags": entry.get("tags", []),
                    })
                    if len(results) >= limit:
                        break
            return results

    # ================================================================
    # 备用与恢复
    # ================================================================

    def export_all(self) -> dict:
        """导出全部数据"""
        return {
            "exported_at": time.time(),
            "total_entries": len(self._cache),
            "data": dict(self._cache),
        }

    def import_data(self, data: dict, overwrite: bool = False):
        """导入数据"""
        with self._lock:
            entries = data.get("data", {})
            for key, entry in entries.items():
                if key in self._cache and not overwrite:
                    continue
                self._cache[key] = entry
                self._index[key] = {
                    "timestamp": entry.get("timestamp", time.time()),
                    "tags": entry.get("tags", []),
                    "size": len(json.dumps(entry.get("value", ""), ensure_ascii=False)),
                }
            self._save()
            logger.info(f"[Storage] 导入 {len(entries)} 条数据")

    # ================================================================
    # 统计
    # ================================================================

    def stats(self) -> dict:
        """存储统计"""
        total_size = sum(idx.get("size", 0) for idx in self._index.values())
        return {
            "total_entries": len(self._cache),
            "total_size_bytes": total_size,
            "total_size_kb": round(total_size / 1024, 2),
            "storage_dir": str(self.storage_dir),
            "index_entries": len(self._index),
        }

    def cleanup_expired(self) -> int:
        """清理过期条目"""
        now = time.time()
        expired = []
        for key, entry in self._cache.items():
            if entry.get("ttl") and (now - entry["timestamp"]) > entry["ttl"]:
                expired.append(key)
        for key in expired:
            self.delete(key)
        if expired:
            logger.debug(f"[Storage] 清理 {len(expired)} 条过期数据")
        return len(expired)

    # ================================================================
    # 内部持久化
    # ================================================================

    def _save(self):
        """持久化到磁盘"""
        try:
            with open(self._data_file, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, ensure_ascii=False, indent=2)
            with open(self._index_file, "w", encoding="utf-8") as f:
                json.dump(self._index, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"[Storage] 持久化失败: {e}")

    def _load(self):
        """从磁盘加载"""
        try:
            if self._data_file.exists():
                with open(self._data_file, "r", encoding="utf-8") as f:
                    self._cache = json.load(f)
                logger.info(f"[Storage] 加载 {len(self._cache)} 条数据")
            if self._index_file.exists():
                with open(self._index_file, "r", encoding="utf-8") as f:
                    self._index = json.load(f)
        except Exception as e:
            logger.warning(f"[Storage] 加载失败: {e}，使用空存储")
            self._cache = {}
            self._index = {}
