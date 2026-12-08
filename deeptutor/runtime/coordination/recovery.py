# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Leader-only recovery of turns whose owner lease has expired."""

from __future__ import annotations

import logging

from deeptutor.services.session.protocol import TurnRepository

from .protocol import RuntimeCoordinator
from .types import TurnFailureCode, TurnStatus

logger = logging.getLogger(__name__)


class TurnRecoveryService:
    def __init__(
        self,
        coordinator: RuntimeCoordinator,
        repository: TurnRepository,
    ) -> None:
        self.coordinator = coordinator
        self.repository = repository
        self.backlog = 0

    async def recover_once(self) -> int:
        turn_ids = await self.coordinator.list_expired_turn_ids()
        self.backlog = len(turn_ids)
        recovered = 0
        for turn_id in turn_ids:
            try:
                outcome = await self._recover_turn(turn_id)
                # An expired id can belong to a different user repository.
                # Do not globally acknowledge it until the leader finds the
                # repository that owns the turn.
                if outcome is None:
                    continue
                if outcome:
                    recovered += 1
                await self.coordinator.acknowledge_expired_turn(turn_id)
            except Exception:
                logger.exception("Failed to recover expired turn %s", turn_id)
        self.backlog = max(0, self.backlog - recovered)
        return recovered

    async def recover_unowned_once(self) -> int:
        """Fail persisted active turns that no live coordinator lease owns.

        This is the restart sweep. A worker crash can leave durable rows in
        ``running`` forever because in-memory coordination has no expired
        lease id left to report. Lease ownership is the liveness signal: an
        active lease, including one for an ``ask_user`` wait, is never
        touched; a leaseless nonterminal row cannot make progress again.
        """
        try:
            turns = await self.repository.list_nonterminal_turns()
        except Exception:
            logger.exception("Failed to list nonterminal turns for orphan recovery")
            return 0
        self.backlog = max(self.backlog, len(turns))
        recovered = 0
        for turn in turns:
            turn_id = str(turn.get("id") or "")
            if not turn_id:
                continue
            try:
                if await self.coordinator.get_lease(turn_id) is not None:
                    continue
                if await self._fail_orphaned_turn(turn):
                    recovered += 1
            except Exception:
                logger.exception("Failed to recover orphaned turn %s", turn_id)
        self.backlog = max(0, self.backlog - recovered)
        return recovered

    async def _fail_orphaned_turn(self, turn: dict, *, stage: str = "startup_recovery") -> bool:
        turn_id = str(turn["id"])
        session_id = str(turn["session_id"])
        lease = await self.coordinator.acquire_turn(turn_id, session_id, "turn-recovery")
        if lease is None:
            return False
        try:
            current = await self.repository.get_turn(turn_id)
            if current is None or current["status"] not in {
                TurnStatus.QUEUED.value,
                TurnStatus.RUNNING.value,
                TurnStatus.WAITING_INPUT.value,
            }:
                return False

            # A restarted coordinator can have an empty stream even though
            # the durable journal already contains a partial response.
            durable = await self.repository.get_events(
                turn_id, after_seq=max(0, int(current.get("last_seq") or 0) - 2)
            )
            last_seq = max((event["seq"] for event in durable), default=0)
            pending = await self.coordinator.read_events(turn_id, after_seq=last_seq)
            tail = durable + pending
            terminal = next(
                (
                    event["metadata"]
                    for event in reversed(tail)
                    if event["type"] == "done"
                    and (event.get("metadata") or {}).get("status")
                    in {
                        TurnStatus.COMPLETED.value,
                        TurnStatus.CANCELLED.value,
                        TurnStatus.FAILED.value,
                    }
                ),
                None,
            )
            previous_error = next(
                (
                    event
                    for event in reversed(tail)
                    if event["type"] == "error"
                    and (event.get("metadata") or {}).get("turn_terminal")
                ),
                None,
            )
            reason = ""
            if terminal is None:
                reason = "The previous run was interrupted before it finished. Please retry."
                terminal = {
                    "status": TurnStatus.FAILED.value,
                    "error_code": TurnFailureCode.WORKER_LOST.value,
                    "retryable": True,
                }
                common = {"source": "turn_recovery", "stage": stage, "session_id": session_id}
                if (
                    previous_error
                    and previous_error["metadata"].get("error_code") == terminal["error_code"]
                ):
                    reason = previous_error["content"]
                else:
                    pending.append(
                        {
                            **common,
                            "type": "error",
                            "content": reason,
                            "metadata": {**terminal, "turn_terminal": True},
                        }
                    )
                pending.append({**common, "type": "done", "content": "", "metadata": terminal})
            elif terminal["status"] == TurnStatus.FAILED.value and previous_error:
                reason = previous_error["content"]

            if await self.coordinator.renew_turn(lease) is None:
                return False
            return await self.repository.transition_turn(
                turn_id,
                terminal["status"],
                expected_status=current["status"],
                fencing_token=int(current.get("fencing_token") or 0),
                error=reason,
                failure_code=str(terminal.get("error_code") or ""),
                retryable=bool(terminal.get("retryable")),
                events=pending,
            )
        finally:
            await self.coordinator.release_turn(lease)

    async def _recover_turn(self, turn_id: str) -> bool | None:
        turn = await self.repository.get_turn(turn_id)
        if turn is None:
            return None
        return await self._fail_orphaned_turn(turn, stage="recovery")


__all__ = ["TurnRecoveryService"]
