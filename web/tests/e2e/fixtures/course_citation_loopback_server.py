"""Loopback WebSocket substitute for the citation reconciliation browser audit."""

from __future__ import annotations

import asyncio
import json
import sys

import websockets

SESSION_ID = "citation-reconcile-session"
TURN_ID = "citation-reconcile-turn"
CITATION = {
    "point_id": "kp_1",
    "title": "Confidence intervals",
    "page": 12,
    "material_id": "cm_1",
    "version": "v1",
    "page_kind": "page",
    "snippet": "A 95% interval covers the truth in 95% of samples.",
}


def event(seq: int, kind: str, content: str = "", metadata: dict | None = None) -> str:
    return json.dumps(
        {
            "protocol_version": "2.0",
            "type": kind,
            "source": "course_study",
            "stage": "responding",
            "content": content,
            "session_id": SESSION_ID,
            "turn_id": TURN_ID,
            "seq": seq,
            "timestamp": 1_700_000_000 + seq,
            "metadata": metadata or {},
        }
    )


INITIAL_EVENTS = [
    event(1, "session", metadata={"session_id": SESSION_ID, "turn_id": TURN_ID}),
    event(2, "content", "A confidence interval"),
    event(3, "sources", metadata={"sources": [CITATION]}),
    event(4, "content", " is a course-grounded answer."),
]

SETTLING_EVENTS = [
    event(
        5,
        "result",
        metadata={
            "response": "A confidence interval is a course-grounded answer.",
            "completed": True,
            "metadata": {
                "course_citations": {
                    "course_id": "statistics",
                    "knowledge_basis": "course",
                    "ok": True,
                    "gap": "",
                    "supplements": [],
                    "citations": [CITATION],
                }
            },
        },
    ),
    event(
        6,
        "done",
        metadata={
            "status": "completed",
            "user_message_id": 101,
            "assistant_message_id": 102,
        },
    ),
]


class LoopbackTurnServer:
    def __init__(self) -> None:
        self.sockets = set()
        self.started = False

    async def websocket(self, connection) -> None:
        self.sockets.add(connection)
        try:
            async for raw in connection:
                try:
                    command = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if command.get("type") == "start_turn" and not self.started:
                    self.started = True
                    for frame in INITIAL_EVENTS:
                        await connection.send(frame)
        finally:
            self.sockets.discard(connection)

    async def settle(self) -> None:
        for connection in tuple(self.sockets):
            for frame in SETTLING_EVENTS:
                await connection.send(frame)

    async def control(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        line = await reader.readline()
        if line.startswith(b"GET /settle") or line.strip() == b"settle":
            await self.settle()
            writer.write(b"HTTP/1.1 200 OK\r\ncontent-length: 2\r\nconnection: close\r\n\r\nok")
        else:
            writer.write(
                b"HTTP/1.1 404 Not Found\r\ncontent-length: 7\r\nconnection: close\r\n\r\nunknown"
            )
        await writer.drain()
        writer.close()
        await writer.wait_closed()


async def main() -> None:
    websocket_port = int(sys.argv[1])
    control_port = int(sys.argv[2])
    server = LoopbackTurnServer()
    async with websockets.serve(server.websocket, "127.0.0.1", websocket_port):
        control = await asyncio.start_server(server.control, "127.0.0.1", control_port)
        async with control:
            print("ready", flush=True)
            await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
