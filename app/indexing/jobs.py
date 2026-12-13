"""后台任务：入队、领取、续租与结束。

租约只用于决定"谁可以继续执行"：每次续租或结束都以 ``lease_owner == worker_id``
且状态仍为 running 为条件，旧 worker 一旦失去所有权立即放弃，
不能覆盖新 owner 的进度。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import IngestJob


class LeaseLost(Exception):
    """租约已被其他 worker 接管：立即放弃当前执行。"""


def enqueue_job(
    session: Session,
    kb_id: int,
    job_type: str,
    payload: dict | None = None,
    *,
    doc_version_id: int | None = None,
) -> IngestJob:
    """登记一个排队中的任务并 flush 取得主键；是否提交由调用方决定。"""
    job = IngestJob(
        kb_id=kb_id, doc_version_id=doc_version_id, job_type=job_type, payload_json=payload or {}
    )
    session.add(job)
    session.flush()
    return job


def claim_next_job(session: Session, worker_id: str, lease_seconds: int) -> IngestJob | None:
    """领取最早的可执行任务：排队中，或租约已过期的运行中任务。"""
    job = session.execute(
        select(IngestJob)
        .where(
            or_(
                IngestJob.status == "queued",
                and_(IngestJob.status == "running", IngestJob.lease_until < func.now()),
            ),
            IngestJob.attempt < IngestJob.max_attempt,
        )
        .order_by(IngestJob.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    ).scalar_one_or_none()
    if job is None:
        return None
    job.status = "running"
    job.attempt += 1
    job.lease_owner = worker_id
    job.lease_until = _lease_until(lease_seconds)
    job.heartbeat_at = func.now()
    session.commit()
    return job


def recover_stuck_jobs(session: Session) -> int:
    """租约过期且重试次数耗尽的任务标记失败。"""
    result = session.execute(
        update(IngestJob)
        .where(
            IngestJob.status == "running",
            IngestJob.lease_until < func.now(),
            IngestJob.attempt >= IngestJob.max_attempt,
        )
        .values(status="failed", error_code="lease_expired")
    )
    session.commit()
    return result.rowcount


def finish_job(
    session_factory: sessionmaker,
    job_id: int,
    worker_id: str,
    *,
    status: str,
    error_code: str | None = None,
    error_detail: str | None = None,
) -> bool:
    """以租约所有者身份结束任务；返回 False 表示租约已易主。"""
    with session_factory() as session:
        result = session.execute(
            _owned(job_id, worker_id).values(
                status=status, error_code=error_code, error_detail=error_detail
            )
        )
        session.commit()
        return result.rowcount > 0


@dataclass
class LeaseKeeper:
    """阶段间与长批次间续租；job_id 为空表示不在任务内执行，什么都不做。"""

    session_factory: sessionmaker
    worker_id: str
    lease_seconds: int
    job_id: int | None = None

    @classmethod
    def detached(cls) -> LeaseKeeper:
        """不绑定任务的空租约：手工构建索引（非 worker 领取）时使用。"""
        return cls(session_factory=None, worker_id="", lease_seconds=0)

    def renew(self) -> None:
        """续租；已不再持有任务时抛 LeaseLost。"""
        if self.job_id is None:
            return
        with self.session_factory() as session:
            result = session.execute(
                _owned(self.job_id, self.worker_id).values(
                    heartbeat_at=func.now(), lease_until=_lease_until(self.lease_seconds)
                )
            )
            session.commit()
            if result.rowcount == 0:
                raise LeaseLost(f"job={self.job_id} 租约已丢失")

    def set_stage(self, stage: str) -> None:
        """记录当前阶段并刷新心跳。"""
        if self.job_id is None:
            return
        with self.session_factory() as session:
            session.execute(
                _owned(self.job_id, self.worker_id).values(stage=stage, heartbeat_at=func.now())
            )
            session.commit()


def _owned(job_id: int, worker_id: str):
    """只匹配仍由该 worker 持有、且处于 running 的任务行。"""
    return update(IngestJob).where(
        IngestJob.id == job_id,
        IngestJob.lease_owner == worker_id,
        IngestJob.status == "running",
    )


def _lease_until(seconds: int):
    return func.now() + func.make_interval(0, 0, 0, 0, 0, 0, seconds)
