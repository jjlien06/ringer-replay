# Ringer Replay

What happens when a voice agent is still speaking and the caller hangs up? This offline example takes the asynchronous call loop from Ringer, a voice agent project, and lets you replay six outcomes in a terminal.

The example runs entirely in memory. It uses fictional dialogue, accepts no phone numbers and has no audio, network, model or account dependencies.

## Run it

Use Python 3.11 or newer. All imports are from the standard library.

```sh
python3 replay.py disconnect
python3 replay.py timeout
python3 replay.py --json
python3 -m unittest -v
```

Running `python3 replay.py` prints every scenario. For example, the timeout case produces this trace.

```text
timeout: timed_out (hangups=1)
  dialing -> ringing -> connected -> deadline_reached -> ended
  Agent: Is the greenhouse open on Sunday?
  Agent: I have to go. Thank you for your time.
```

## What the runner does

[The call loop](replay.py) starts one task for the session and one for the remote disconnect. It waits for the first task to finish or for the conversation deadline to expire. The difference matters because a remote disconnect should stop speech immediately, while a local deadline still allows a brief goodbye.

| Scenario | Trigger | Result |
| --- | --- | --- |
| `answered` | Session finishes | Keep both turns |
| `no-answer` | Ringing ends without a connection | Skip the session |
| `busy` | Line reports busy | Preserve the busy outcome |
| `disconnect` | Remote side hangs up mid-session | Cancel the session without speaking again |
| `timeout` | Conversation runs past its deadline | Give the session a bounded window to finish |
| `session-error` | Session raises a scripted exception | Preserve the partial transcript and report failure |

The runner keeps listening for a remote hangup during the goodbye. It cancels and awaits outstanding tasks before hanging up once. [The tests](test_replay.py) force a stuck goodbye, disconnect mid-speech and cancel the runner externally. They check that cancellation reaches the caller and no call tasks remain pending.

## Extraction scope

This example adapts Ringer's `run_call`, `_converse`, call states and fake phone line. It folds the line into a scripted call, shortens timeouts and reports the termination reason directly. A synthetic session replaces speech recognition, model inference and speech synthesis. Real dialing, account configuration, transcript storage and model-generated summaries are omitted.

The traces exercise call coordination. They provide no measurements of voice quality, model accuracy or live telephony reliability.
