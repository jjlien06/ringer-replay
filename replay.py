"""Replay Ringer's async call lifecycle using an in-memory phone line."""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Literal


class CallState(str, Enum):
    DIALING = "dialing"
    RINGING = "ringing"
    CONNECTED = "connected"
    ENDED = "ended"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"


@dataclass(frozen=True)
class Scenario:
    answer: CallState = CallState.CONNECTED
    session: Literal["complete", "wait", "error"] = "complete"
    end_after: float | None = None
    max_seconds: float = 1.0


SCENARIOS = {
    "answered": Scenario(),
    "no-answer": Scenario(answer=CallState.NO_ANSWER),
    "busy": Scenario(answer=CallState.BUSY),
    "disconnect": Scenario(session="wait", end_after=0.01),
    "timeout": Scenario(session="wait", max_seconds=0.01),
    "session-error": Scenario(session="error"),
}


@dataclass
class Record:
    outcome: str = "failed"
    events: list[str] = field(default_factory=list)
    transcript: list[str] = field(default_factory=list)
    hangups: int = 0


class FakeCall:
    """Replay dialing, a scripted answer, and an optional far-end hangup."""

    def __init__(self, scenario: Scenario, record: Record):
        self.scenario = scenario
        self.record = record
        self._ended = asyncio.Event()
        self.set_state(CallState.DIALING)

    def set_state(self, state: CallState) -> None:
        self.state = state
        self.record.events.append(state.value)

    async def wait_connected(self) -> CallState:
        self.set_state(CallState.RINGING)
        await asyncio.sleep(0)
        self.set_state(self.scenario.answer)
        return self.state

    async def wait_ended(self) -> None:
        if self.scenario.end_after is not None:
            await asyncio.sleep(self.scenario.end_after)
            self.record.events.append("remote_hangup")
            self._ended.set()
        await self._ended.wait()

    async def hangup(self) -> None:
        self.record.hangups += 1
        self.set_state(CallState.ENDED)
        self._ended.set()


class SessionFailure(Exception):
    """An expected failure injected by a replay scenario."""


class ScriptedSession:
    """A synthetic conversation in place of the voice and model pipeline."""

    def __init__(self, scenario: Scenario, record: Record):
        self.scenario = scenario
        self.record = record
        self._finished = asyncio.Event()

    async def run(self) -> None:
        self.record.transcript.append("Agent: Is the greenhouse open on Sunday?")
        if self.scenario.session == "error":
            raise SessionFailure("Synthetic session failure")
        if self.scenario.session == "wait":
            await self._finished.wait()
        else:
            self.record.transcript.append("Callee: Yes, from noon to four.")

    async def say_and_end(self) -> None:
        self.record.transcript.append("Agent: I have to go. Thank you for your time.")
        self._finished.set()


async def _converse(session: ScriptedSession, call: FakeCall, max_seconds: float) -> str:
    """Keep listening for remote hangups until the session and goodbye finish."""
    run = asyncio.create_task(session.run())
    ended = asyncio.create_task(call.wait_ended())
    tasks = {run, ended}
    try:
        done, _ = await asyncio.wait(
            tasks, timeout=max_seconds, return_when=asyncio.FIRST_COMPLETED
        )
        if run in done:
            run.result()  # Surface a session failure before recording success.
            return "answered"
        if ended in done:
            ended.result()
            return "disconnected"

        call.record.events.append("deadline_reached")

        async def wrap_up():
            await session.say_and_end()
            await run

        goodbye = asyncio.create_task(wrap_up())
        tasks.add(goodbye)
        done, _ = await asyncio.wait(
            {goodbye, ended}, timeout=0.1, return_when=asyncio.FIRST_COMPLETED
        )
        if ended in done:
            ended.result()
            return "disconnected"
        if goodbye in done:
            goodbye.result()
        else:
            call.record.events.append("wrapup_expired")
        return "timed_out"
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def run_call(scenario: Scenario) -> Record:
    record = Record()
    call = FakeCall(scenario, record)
    try:
        state = await call.wait_connected()
        if state == CallState.CONNECTED:
            session = ScriptedSession(scenario, record)
            record.outcome = await _converse(session, call, scenario.max_seconds)
        elif state in (CallState.NO_ANSWER, CallState.BUSY):
            record.outcome = state.value
    except SessionFailure as error:
        record.events.append(str(error))
    finally:
        await call.hangup()
    return record


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", choices=[*SCENARIOS, "all"], default="all")
    parser.add_argument("--json", action="store_true", help="write a JSON array")
    args = parser.parse_args()
    names = list(SCENARIOS) if args.scenario == "all" else [args.scenario]
    records = []
    for name in names:
        record = await run_call(SCENARIOS[name])
        if args.json:
            records.append({"scenario": name, **asdict(record)})
        else:
            print(f"{name}: {record.outcome} (hangups={record.hangups})")
            print("  " + " -> ".join(record.events))
            for turn in record.transcript:
                print("  " + turn)
    if args.json:
        print(json.dumps(records, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
