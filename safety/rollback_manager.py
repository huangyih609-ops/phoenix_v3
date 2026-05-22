"""
Phoenix v3 版本回滚管理器
职责：程序报错/配置错乱/运行异常时一键回溯至上一稳定可用版本
策略：快照链 + 自动健康检查 + 回滚验证
"""
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from dataclasses import dataclass, field
from config.settings import BACKUPS_DIR, get_config
from safety.backup_manager import BackupManager, Snapshot
from utils.logger import PhoenixLogger

logger = PhoenixLogger.get_logger("rollback")


@dataclass
class RollbackRecord:
    """回滚操作记录"""
    timestamp: float = field(default_factory=time.time)
    from_version: str = ""
    to_version: str = ""
    reason: str = ""
    success: bool = False
    files_restored: List[str] = field(default_factory=list)
    verification_result: str = ""


@dataclass
class StabilityMark:
    """稳定性标记——标记某个快照为"稳定版本" """
    version_id: str
    marked_at: float = field(default_factory=time.time)
    marked_by: str = "system"
    reason: str = ""
    health_score: float = 100.0


class RollbackManager:
    """
    版本回滚管理器

    核心功能：
    - rollback(): 一键回滚到指定版本
    - rollback_to_latest_stable(): 回滚到最新稳定版本
    - rollback_to_previous(): 回滚到上一个版本
    - mark_stable(): 标记稳定版本
    - auto_detect_and_rollback(): 自动检测异常并回滚
    - verify_rollback(): 回滚后健康验证
    """

    def __init__(self, backup_manager: Optional[BackupManager] = None):
        self.backup_manager = backup_manager or BackupManager()
        self._rollback_history: List[RollbackRecord] = []
        self._stability_marks: Dict[str, StabilityMark] = {}
        self._health_checks: List[Callable[[], bool]] = []
        self._history_file = BACKUPS_DIR / "rollback_history.json"
        self._stability_file = BACKUPS_DIR / "stability_marks.json"
        self._load_state()

    # ================================================================
    # 回滚操作
    # ================================================================

    def rollback(self, version_id: str, target_dir: Optional[Path] = None,
                 reason: str = "用户手动回滚", verify: bool = True) -> RollbackRecord:
        """
        回滚到指定版本

        流程：
        1. 创建当前状态备份（安全网）
        2. 恢复目标快照
        3. 运行健康检查（如果提供了）
        4. 记录回滚日志
        """
        current_snapshot = self.backup_manager.get_latest_snapshot()
        target_snapshot = self.backup_manager.get_snapshot(version_id)

        if not target_snapshot:
            record = RollbackRecord(
                from_version=current_snapshot.version_id if current_snapshot else "unknown",
                to_version=version_id,
                reason=reason,
                success=False,
            )
            self._add_record(record)
            return record

        # 第1步：安全网——先备份当前状态
        safety_snapshot = None
        if current_snapshot and current_snapshot.version_id != version_id:
            logger.info(f"[Rollback] 创建回滚前安全备份...")
            safety_snapshot = self.backup_manager.create_snapshot(
                files=target_snapshot.files,
                description=f"回滚前安全网 - 回滚至 {version_id}",
                trigger="pre_rollback",
            )

        # 第2步：执行恢复
        logger.warning(f"[Rollback] 开始回滚: {current_snapshot.version_id if current_snapshot else '?'} → {version_id}")
        result = self.backup_manager.restore_snapshot(
            version_id=version_id,
            target_dir=target_dir,
            overwrite=True,
        )

        # 第3步：验证
        verification = "skipped"
        if verify:
            verification = "passed" if self.verify_rollback() else "failed"

        # 第4步：记录
        record = RollbackRecord(
            from_version=current_snapshot.version_id if current_snapshot else "none",
            to_version=version_id,
            reason=reason,
            success=result["success"],
            files_restored=result.get("restored", []),
            verification_result=verification,
        )
        self._add_record(record)
        self._save_state()

        logger.info(f"[Rollback] 回滚完成: {'成功' if record.success else '失败'}, 验证: {verification}")
        return record

    def rollback_to_latest_stable(self, reason: str = "自动回滚至稳定版本") -> RollbackRecord:
        """回滚到最新标记的稳定版本"""
        if not self._stability_marks:
            # 没有稳定标记，回滚到上一个版本
            return self.rollback_to_previous(reason="无稳定标记，回滚到上一版本")

        latest_stable = max(
            self._stability_marks.values(),
            key=lambda m: m.marked_at,
        )

        return self.rollback(
            version_id=latest_stable.version_id,
            reason=reason,
        )

    def rollback_to_previous(self, reason: str = "回滚到上一版本") -> RollbackRecord:
        """回滚到上一个版本（倒数第二个快照）"""
        snapshots = self.backup_manager._snapshots
        if len(snapshots) < 2:
            record = RollbackRecord(reason=reason, success=False)
            record.verification_result = "无可用回滚版本"
            self._add_record(record)
            return record

        previous = snapshots[-2]
        return self.rollback(version_id=previous.version_id, reason=reason)

    # ================================================================
    # 稳定性管理
    # ================================================================

    def mark_stable(self, version_id: str = None, reason: str = "",
                    health_score: float = 100.0) -> StabilityMark:
        """标记稳定版本"""
        vid = version_id or (
            self.backup_manager.get_latest_snapshot().version_id
            if self.backup_manager._snapshots else None
        )
        if not vid:
            raise ValueError("无可用快照")

        mark = StabilityMark(
            version_id=vid,
            marked_by="user",
            reason=reason or "用户手动标记",
            health_score=health_score,
        )
        self._stability_marks[vid] = mark
        self._save_state()

        logger.info(f"[Rollback] 标记稳定版本: {vid} (健康分={health_score})")
        return mark

    def get_stable_versions(self) -> List[dict]:
        """获取所有稳定版本标记"""
        return [
            {
                "version_id": m.version_id,
                "marked_at": m.marked_at,
                "reason": m.reason,
                "health_score": m.health_score,
            }
            for m in sorted(self._stability_marks.values(), key=lambda m: m.marked_at, reverse=True)
        ]

    # ================================================================
    # 自动检测与回滚
    # ================================================================

    def register_health_check(self, check_fn: Callable[[], bool]):
        """注册健康检查函数"""
        self._health_checks.append(check_fn)
        logger.debug(f"[Rollback] 注册健康检查: {check_fn.__name__}")

    def auto_detect_and_rollback(self) -> Optional[RollbackRecord]:
        """
        自动检测异常并回滚
        运行所有健康检查 → 任一失败 → 自动回滚到稳定版本
        """
        if not self._health_checks:
            logger.debug("[Rollback] 无健康检查注册，跳过自动检测")
            return None

        # 运行所有健康检查
        all_healthy = True
        failed_checks = []
        for check in self._health_checks:
            try:
                if not check():
                    all_healthy = False
                    failed_checks.append(check.__name__)
            except Exception as e:
                all_healthy = False
                failed_checks.append(f"{check.__name__}: {e}")

        if all_healthy:
            return None  # 健康，无需回滚

        # 检测到异常，自动回滚
        reason = f"自动检测到异常: {', '.join(failed_checks)}"
        logger.error(f"[Rollback] 异常检测触发自动回滚: {reason}")
        return self.rollback_to_latest_stable(reason=reason)

    def verify_rollback(self) -> bool:
        """验证回滚结果——运行健康检查确认系统恢复正常"""
        if not self._health_checks:
            return True  # 无健康检查则默认通过

        for check in self._health_checks:
            try:
                if not check():
                    logger.warning(f"[Rollback] 验证失败: {check.__name__}")
                    return False
            except Exception:
                return False

        return True

    # ================================================================
    # 历史与统计
    # ================================================================

    def get_history(self, limit: int = 20) -> List[dict]:
        """获取回滚历史"""
        return [
            {
                "timestamp": r.timestamp,
                "from": r.from_version,
                "to": r.to_version,
                "reason": r.reason,
                "success": r.success,
                "verification": r.verification_result,
            }
            for r in self._rollback_history[-limit:]
        ]

    def get_stats(self) -> dict:
        return {
            "total_rollbacks": len(self._rollback_history),
            "successful_rollbacks": sum(1 for r in self._rollback_history if r.success),
            "stable_versions": len(self._stability_marks),
            "health_checks": len(self._health_checks),
            "backup_stats": self.backup_manager.get_stats(),
        }

    # ================================================================
    # 内部
    # ================================================================

    def _add_record(self, record: RollbackRecord):
        self._rollback_history.append(record)
        if len(self._rollback_history) > 200:
            self._rollback_history = self._rollback_history[-200:]

    def _save_state(self):
        """持久化回滚历史 + 稳定标记"""
        try:
            with open(self._history_file, "w", encoding="utf-8") as f:
                json.dump([{
                    "timestamp": r.timestamp,
                    "from_version": r.from_version,
                    "to_version": r.to_version,
                    "reason": r.reason,
                    "success": r.success,
                    "files_restored": r.files_restored,
                    "verification_result": r.verification_result,
                } for r in self._rollback_history], f, ensure_ascii=False, indent=2)

            with open(self._stability_file, "w", encoding="utf-8") as f:
                json.dump({
                    vid: {"version_id": m.version_id, "marked_at": m.marked_at,
                          "marked_by": m.marked_by, "reason": m.reason,
                          "health_score": m.health_score}
                    for vid, m in self._stability_marks.items()
                }, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.debug(f"[Rollback] 状态持久化失败: {e}")

    def _load_state(self):
        """加载持久化状态"""
        try:
            if self._history_file.exists():
                with open(self._history_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for d in data:
                    self._rollback_history.append(RollbackRecord(**d))

            if self._stability_file.exists():
                with open(self._stability_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for vid, d in data.items():
                    self._stability_marks[vid] = StabilityMark(**d)
        except Exception as e:
            logger.debug(f"[Rollback] 状态加载失败: {e}")
