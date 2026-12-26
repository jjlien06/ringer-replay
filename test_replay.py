import asyncio
import unittest
from unittest.mock import patch

from replay import SCENARIOS, FakeCall, Scenario, ScriptedSession, run_call


class CallTests(unittest.IsolatedAsyncioTestCase):
    async def replay(self, name):
        initial_tasks = asyncio.all_tasks()
        record = await run_call(SCENARIOS[name])
        self.assertEqual(record.hangups, 1)
        self.assertEqual(record.events[-1], "ended")
        self.assertFalse(asyncio.all_tasks() - initial_tasks, "unfinished call tasks")
        return record

    async def test_session_completes(self):
        record = await self.replay("answered")
        self.assertEqual(record.outcome, "answered")
        self.assertEqual(record.events, ["dialing", "ringing", "connected", "ended"])
        self.assertIn("noon to four", record.transcript[-1])

    async def test_unanswered_calls_never_start_a_session(self):
        for name, reason in [("busy", "busy"), ("no-answer", "no_answer")]:
            with self.subTest(name=name):
                record = await self.replay(name)
                self.assertEqual(record.outcome, reason)
                self.assertEqual(record.transcript, [])
                self.assertNotIn("connected", record.events)

    async def test_remote_hangup_stops_the_session_without_a_goodbye(self):
        record = await self.replay("disconnect")
        self.assertEqual(record.outcome, "disconnected")
        self.assertIn("remote_hangup", record.events)
        self.assertEqual(len(record.transcript), 1)

    async def test_deadline_initiates_polite_wrapup(self):
        record = await self.replay("timeout")
        self.assertEqual(record.outcome, "timed_out")
        self.assertIn("Thank you", record.transcript[-1])
        self.assertNotIn("wrapup_expired", record.events)

    async def test_unresponsive_wrapup_is_bounded(self):
        async def stuck(_session):
            await asyncio.Event().wait()

        with patch.object(ScriptedSession, "say_and_end", stuck):
            record = await asyncio.wait_for(self.replay("timeout"), timeout=2)
        self.assertEqual(record.outcome, "timed_out")
        self.assertIn("wrapup_expired", record.events)

    async def test_remote_hangup_interrupts_a_slow_goodbye(self):
        speaking = asyncio.Event()
        stopped = asyncio.Event()

        async def slow_goodbye(_session):
            speaking.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        async def disconnect_during_goodbye(call):
            await speaking.wait()
            call.record.events.append("remote_hangup")

        with patch.object(ScriptedSession, "say_and_end", slow_goodbye), \
             patch.object(FakeCall, "wait_ended", disconnect_during_goodbye):
            record = await asyncio.wait_for(self.replay("timeout"), timeout=2)
        self.assertEqual(record.outcome, "disconnected")
        self.assertTrue(stopped.is_set())
        self.assertEqual(record.events[-3:], ["deadline_reached", "remote_hangup", "ended"])

    async def test_session_error_retains_partial_transcript(self):
        record = await self.replay("session-error")
        self.assertEqual(record.outcome, "failed")
        self.assertEqual(len(record.transcript), 1)
        self.assertIn("Synthetic session failure", record.events)

    async def test_external_cancellation_propagates_after_hangup(self):
        started = asyncio.Event()
        initial_tasks = asyncio.all_tasks()

        async def wait_for_cancel(session):
            started.set()
            await asyncio.Event().wait()

        with patch.object(ScriptedSession, "run", wait_for_cancel), \
             patch.object(FakeCall, "hangup", autospec=True) as hangup:
            task = asyncio.create_task(run_call(Scenario(max_seconds=60)))
            await asyncio.wait_for(started.wait(), timeout=2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            hangup.assert_awaited_once()
        self.assertFalse(asyncio.all_tasks() - initial_tasks)


if __name__ == "__main__":
    unittest.main()
