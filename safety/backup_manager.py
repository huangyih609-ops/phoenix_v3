"""
Phoenix v3 自动备份管理器
职责：每次模块更新/配置修改/代码改动后自动存档版本快照，记录改动日志
策略：增量备份 + 版本链 + 自动清理
"""
import os
import json
import shutil
import hashlib
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field
from config.settings import BACKUPS_DIR, get_config
from utils.logger import PhoenixLogger

logger = PhoenixLogger.get_logger("backup")


@dataclass
class Snapshot:
    """版本快照"""
    version_id: str
    timestamp: float = field(default_factory=time.time)
    timestamp_iso: str = ""
    description: str = ""
    files: List[str] = field(default_factory=list)
    file_hashes: Dict[str, str] = field(default_factory=dict)
    trigger: str = "manual"  # auto/manual/pre_update
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.timestamp_iso:
            from datetime import datetime
            self.timestamp_iso = datetime.fromtimestamp(self.timestamp).isoformat()


class BackupManager:
    """
    自动备份管理器

    功能：
    - create_snapshot(): 创建版本快照
    - list_snapshots(): 列出所有快照
    - get_snapshot(): 获取指定快照详情
    - restore_snapshot(): 恢复指定快照
    - cleanup(): 清理旧快照
    - diff_snapshots(): 对比两个快照差异
    """

    def __init__(self, backup_dir: Optional[Path] = None):
        self.backup_dir = Path(backup_dir or BACKUPS_DIR)
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self._index_file = self.backup_dir / "snapshot_index.json"
        self._max_versions = get_config().safety_backup_max_versions
        self._snapshots: List[Snapshot] = self._load_index()

    # ================================================================
    # 快照创建
    # ================================================================

    def create_snapshot(
        self,
        files: List[str],
        description: str = "",
        trigger: str = "auto",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Snapshot:
        """
        创建版本快照

        参数：
            files: 要备份的文件路径列表
            description: 快照描述
            trigger: 触发方式（auto=自动, manual=手动, pre_update=更新前）
            metadata: 附加元数据
        """
        version_id = self._generate_version_id()
        snapshot_dir = self.backup_dir / version_id
        snapshot_dir.mkdir(parents=True, exist_ok=True)

        file_hashes = {}
        backed_up = []

        # 备份每个文件
        for file_path in files:
            src = Path(file_path)
            if not src.exists():
                logger.warning(f"[Backup] 文件不存在，跳过: {file_path}")
                continue

            # 保持目录结构
            relative = src.relative_to(src.anchor) if src.is_absolute() else src
            dest = snapshot_dir / relative.name
            # 避免路径过深，只保留文件名
            shutil.copy2(str(src), str(dest))

            file_hashes[str(relative)] = self._hash_file(src)
            backed_up.append(str(relative))

        # 创建快照记录
        snapshot = Snapshot(
            version_id=version_id,
            description=description or f"Backup at {version_id}",
            files=backed_up,
            file_hashes=file_hashes,
            trigger=trigger,
            metadata=metadata or {},
        )

        # 保存快照元数据
        meta_file = snapshot_dir / "snapshot.json"
        with open(meta_file, "w", encoding="utf-8") as f:
            json.dump(self._snapshot_to_dict(snapshot), f, ensure_ascii=False, indent=2)

        # 更新索引
        self._snapshots.append(snapshot)
        self._save_index()

        # 自动清理旧快照
        if len(self._snapshots) > self._max_versions:
            self.cleanup()

        logger.info(f"[Backup] 创建快照 {version_id}: {len(backed_up)}个文件, {description}")
        return snapshot

    def create_pre_update_snapshot(self, module_name: str, files: List[str]) -> Snapshot:
        """更新前自动备份（便捷方法）"""
        return self.create_snapshot(
            files=files,
            description=f"更新前自动备份 - {module_name}",
            trigger="pre_update",
            metadata={"module": module_name},
        )

    # ================================================================
    # 快照查询
    # ================================================================

    def list_snapshots(self, limit: int = 20) -> List[dict]:
        """列出所有快照（最新在前）"""
        return [
            {
                "version_id": s.version_id,
                "timestamp": s.timestamp_iso,
                "description": s.description,
                "file_count": len(s.files),
                "trigger": s.trigger,
            }
            for s in reversed(self._snapshots[-limit:])
        ]

    def get_snapshot(self, version_id: str) -> Optional[Snapshot]:
        """获取指定快照详情"""
        for s in self._snapshots:
            if s.version_id == version_id:
                return s
        return None

    def get_latest_snapshot(self) -> Optional[Snapshot]:
        """获取最新快照"""
        return self._snapshots[-1] if self._snapshots else None

    # ================================================================
    # 快照恢复
    # ================================================================

    def restore_snapshot(self, version_id: str, target_dir: Optional[Path] = None,
                         overwrite: bool = False) -> dict:
        """
        恢复指定快照

        参数：
            version_id: 快照版本ID
            target_dir: 目标恢复目录（默认原位置）
            overwrite: 是否覆盖已有文件

        返回：恢复结果
        """
        snapshot = self.get_snapshot(version_id)
        if not snapshot:
            return {"success": False, "error": f"快照 {version_id} 不存在"}

        snapshot_dir = self.backup_dir / version_id
        if not snapshot_dir.exists():
            return {"success": False, "error": f"快照目录 {version_id} 已损坏"}

        restored = []
        skipped = []
        failed = []

        for filename in snapshot.files:
            src = snapshot_dir / Path(filename).name
            if target_dir:
                dest = target_dir / Path(filename).name
            else:
                dest = Path(filename)

            if dest.exists() and not overwrite:
                skipped.append(str(dest))
                continue

            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(src), str(dest))
                restored.append(str(dest))
            except Exception as e:
                failed.append({"file": str(dest), "error": str(e)})

        logger.info(f"[Backup] 恢复快照 {version_id}: {len(restored)}个文件已恢复, {len(skipped)}个跳过")
        return {
            "success": len(failed) == 0,
            "version_id": version_id,
            "restored": restored,
            "skipped": skipped,
            "failed": failed,
        }

    # ================================================================
    # 差异对比
    # ================================================================

    def diff_snapshots(self, version_id_a: str, version_id_b: str) -> dict:
        """对比两个快照的文件差异"""
        snap_a = self.get_snapshot(version_id_a)
        snap_b = self.get_snapshot(version_id_b)

        if not snap_a or not snap_b:
            return {"error": "快照不存在"}

        files_a = set(snap_a.files)
        files_b = set(snap_b.files)

        added = files_b - files_a
        removed = files_a - files_b
        modified = []

        for f in files_a & files_b:
            if snap_a.file_hashes.get(f) != snap_b.file_hashes.get(f):
                modified.append(f)

        return {
            "snapshot_a": version_id_a,
            "snapshot_b": version_id_b,
            "added": list(added),
            "removed": list(removed),
            "modified": modified,
        }

    # ================================================================
    # 维护
    # ================================================================

    def cleanup(self, keep: int = None) -> int:
        """清理旧快照，保留最近N个"""
        keep = keep or self._max_versions
        if len(self._snapshots) <= keep:
            return 0

        to_remove = self._snapshots[:-keep]
        removed = 0

        for snapshot in to_remove:
            snapshot_dir = self.backup_dir / snapshot.version_id
            if snapshot_dir.exists():
                shutil.rmtree(snapshot_dir)
                removed += 1
            self._snapshots.remove(snapshot)

        self._save_index()
        logger.info(f"[Backup] 清理 {removed} 个旧快照，保留 {len(self._snapshots)} 个")
        return removed

    def get_stats(self) -> dict:
        """获取备份统计信息"""
        total_size = 0
        for s in self._snapshots:
            snapshot_dir = self.backup_dir / s.version_id
            if snapshot_dir.exists():
                total_size += sum(f.stat().st_size for f in snapshot_dir.rglob("*") if f.is_file())

        return {
            "total_snapshots": len(self._snapshots),
            "max_versions": self._max_versions,
            "total_size_mb": round(total_size / (1024 * 1024), 2),
            "backup_dir": str(self.backup_dir),
            "latest": self._snapshots[-1].version_id if self._snapshots else None,
        }

    # ================================================================
    # 内部辅助
    # ================================================================

    def _generate_version_id(self) -> str:
        """生成版本ID: v_YYYYMMDD_HHMMSS_micro"""
        from datetime import datetime
        now = datetime.now()
        return f"v_{now.strftime('%Y%m%d_%H%M%S')}_{now.microsecond // 1000:03d}"

    def _hash_file(self, path: Path) -> str:
        """计算文件SHA256哈希"""
        sha = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha.update(chunk)
        return sha.hexdigest()[:16]

    def _snapshot_to_dict(self, snapshot: Snapshot) -> dict:
        return {
            "version_id": snapshot.version_id,
            "timestamp": snapshot.timestamp,
            "timestamp_iso": snapshot.timestamp_iso,
            "description": snapshot.description,
            "files": snapshot.files,
            "file_hashes": snapshot.file_hashes,
            "trigger": snapshot.trigger,
            "metadata": snapshot.metadata,
        }

    def _save_index(self):
        """持久化快照索引"""
        with open(self._index_file, "w", encoding="utf-8") as f:
            json.dump([self._snapshot_to_dict(s) for s in self._snapshots], f, ensure_ascii=False, indent=2)

    def _load_index(self) -> List[Snapshot]:
        """加载快照索引"""
        if not self._index_file.exists():
            return []
        try:
            with open(self._index_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return [
                Snapshot(
                    version_id=d["version_id"],
                    timestamp=d["timestamp"],
                    timestamp_iso=d.get("timestamp_iso", ""),
                    description=d.get("description", ""),
                    files=d.get("files", []),
                    file_hashes=d.get("file_hashes", {}),
                    trigger=d.get("trigger", "manual"),
                    metadata=d.get("metadata", {}),
                )
                for d in data
            ]
        except Exception as e:
            logger.warning(f"[Backup] 加载索引失败: {e}")
            return []
