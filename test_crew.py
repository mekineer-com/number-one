import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
from crew import read_new


def w(path, rows, mode='a'):
    with open(path, mode) as f:
        f.write(''.join(json.dumps(r) + '\n' for r in rows))


def claude(ts, text, stop='end_turn', side=False):
    return {'type': 'assistant', 'timestamp': ts, 'isSidechain': side,
            'message': {'stop_reason': stop, 'content': [{'type': 'text', 'text': text}]}}


def human(ts, text, kind='human'):
    return {'type': 'user', 'timestamp': ts, 'origin': {'kind': kind},
            'message': {'role': 'user', 'content': text}}


def codex(ts, text, kind='task_complete'):
    key = 'last_agent_message' if kind == 'task_complete' else 'message'
    return {'type': 'event_msg', 'timestamp': ts, 'payload': {'type': kind, key: text}}


d = tempfile.mkdtemp()
# Two advisors can watch the same transcript without consuming each other's replies.
script = Path(d) / 'crew.py'
shutil.copyfile(Path(__file__).with_name('crew.py'), script)
w(Path(d) / 'shared.jsonl', [codex('1', 'shared answer')])
for name in ('East', 'West'):
    folder = Path(d) / name
    folder.mkdir()
    (folder / 'crew.py').symlink_to('../crew.py')
    (folder / 'roster.json').write_text(json.dumps({'sessions': {'A': ['codex', 'shared.jsonl']}}))
    run = [sys.executable, 'crew.py']
    assert b'shared answer' in subprocess.check_output(run, cwd=folder, env={'HOME': d})
    assert not subprocess.check_output(run, cwd=folder, env={'HOME': d})

p = os.path.join(d, 'c.jsonl')
w(p, [claude('1', 'old'), claude('2', 'mid'), claude('3', 'tool', 'tool_use'), claude('4', 'sub', side=True)], 'w')
st = {}
assert read_new(p, 'claude', st) == [('2', False, 'mid')]    # first run: latest only
w(p, [human('5', 'do it'), human('6', '<task-notification>', 'task-notification'), claude('7', 'done')])
with open(p, 'a') as f:
    f.write('{"type":"assistant","half')                      # in-progress line ignored
assert read_new(p, 'claude', st) == [('5', True, 'do it'), ('7', False, 'done')]
assert read_new(p, 'claude', st) == []

q = os.path.join(d, 'x.jsonl')                                 # rewritten file (new inode): no repeats
w(q, [claude('7', 'done'), claude('8', 'after swap')], 'w')
os.replace(q, p)
assert read_new(p, 'claude', st) == [('8', False, 'after swap')]

r = os.path.join(d, 'r.jsonl')
w(r, [codex('a', 'one'), {'type': 'event_msg', 'payload': {'type': 'task_started'}}, codex('b', 'two')], 'w')
st = {}
assert read_new(r, 'codex', st) == [('b', False, 'two')]
w(r, [codex('c', 'go', 'user_message'), codex('d', 'went')])
assert read_new(r, 'codex', st) == [('c', True, 'go'), ('d', False, 'went')]
w(r, [{'type': 'event_msg', 'timestamp': 'e', 'payload': {'type': 'context_compacted'}}])
assert read_new(r, 'codex', st) == [('e', True, '/compact (context compacted)')]

# Interim finals while subagents run are held; only the latest is emitted
launch = {'type': 'user', 'timestamp': 'g', 'toolUseResult': {'backgroundTaskId': 'job1'},
          'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'T1', 'content': 'shell output'}]}}
done = {'type': 'user', 'timestamp': 'i', 'origin': {'kind': 'task-notification'},
        'message': {'content': '<task-notification>\n<tool-use-id>T1</tool-use-id>\n'}}
st = {}
read_new(p, 'claude', st)
w(p, [launch, claude('h', 'started')])
assert read_new(p, 'claude', st) == []
w(p, [done, claude('j', 'result')])
assert read_new(p, 'claude', st) == [('j', False, 'result')]
queued = {'type': 'queue-operation', 'timestamp': 'm',
          'content': '<task-notification>\n<tool-use-id>T2</tool-use-id>\n'}
w(p, [dict(launch, timestamp='k', message={'content': [dict(launch['message']['content'][0], tool_use_id='T2')]}),
      claude('l', 'a'), queued, claude('n', 'b')])             # queued, final written before delivery
assert read_new(p, 'claude', st) == []
w(p, [dict(done, timestamp='n1', message={'content': '<task-notification>\n<tool-use-id>T2</tool-use-id>\n'}),
      claude('n2', 'b2')])                                      # delivery lands next poll
assert read_new(p, 'claude', st) == [('n2', False, 'b2')]
interim = dict(queued, timestamp='n35', content='<task-notification>\n<tool-use-id>T2</tool-use-id>\n'
               '<note>This agent stopped with background work of its own still running.</note>')
w(p, [dict(launch, timestamp='n3', message={'content': [dict(launch['message']['content'][0], tool_use_id='T2')]}),
      interim, claude('n4', 'waiting'), dict(queued, timestamp='n45'),
      dict(done, timestamp='n46', message={'content': '<task-notification>\n<tool-use-id>T2</tool-use-id>\n'}), claude('n5', 'verdict')])  # agent's own bash still running
assert read_new(p, 'claude', st) == [('n5', False, 'verdict')]
deliver = {'type': 'user', 'timestamp': 'n65', 'message': {'content': '<task-notification>\n<tool-use-id>T2</tool-use-id>\n'}}
w(p, [dict(launch, timestamp='n55', message={'content': [dict(launch['message']['content'][0], tool_use_id='T2')]}),
      dict(queued, timestamp='n6'), claude('n62', 'still waiting'), deliver, claude('n7', 'all done')])  # queued while idle
assert read_new(p, 'claude', st) == [('n7', False, 'all done')]
w(p, [dict(launch, timestamp='o'), claude('p', 'held'), human('q', 'hey')])  # never notified
assert read_new(p, 'claude', st) == [('q', True, 'hey')]
w(p, [claude('r', 'answer'), claude('s', 'interim')])          # reply to the user is never held
assert read_new(p, 'claude', st) == [('r', False, 'answer')]
assert list(st['pend']) == ['T1|job1'] and st['acc'] == ['interim']

# The user's message is held until the agent replies, then both print as one event
import contextlib, io, crew
# Pills start one pill plus 8px above the bottom edge, then stack upward past taken slots
assert crew.slot(1000, 24, set()) == 1000 - 24 - 8 - 24 - 4 == 940
assert crew.slot(1000, 24, {940}) == 912
crew.HOME, crew.ROSTER, crew.USER = d, {'A': ('codex', 'h.jsonl')}, 'Sam'  # the user's own name labels their lines
h = os.path.join(d, 'h.jsonl')
w(h, [codex('a', 'old')], 'w')
state, held = {}, []
with contextlib.redirect_stdout(io.StringIO()):
    crew.check(state, 0, set(), held=held)
w(h, [codex('b', 'hi', 'user_message')])
out = io.StringIO()
with contextlib.redirect_stdout(out):
    assert crew.check(state, 0, set(), held=held) is False
assert out.getvalue() == '' and len(held) == 1
w(h, [codex('c', 'hello')])
with contextlib.redirect_stdout(out):
    assert crew.check(state, 0, set(), held=held) is True
assert out.getvalue().index('Sam → A') < out.getvalue().index('## A @ c') and not held
# A P: exchange is held whole; it prints with the next ordinary final
w(h, [codex('p1', 'P: just us', 'user_message'), codex('p2', 'ok')])
out = io.StringIO()
with contextlib.redirect_stdout(out):
    assert crew.check(state, 0, set(), held=held) is False
assert out.getvalue() == '' and len(held) == 2
w(h, [codex('p3', 'done')])
with contextlib.redirect_stdout(out):
    assert crew.check(state, 0, set(), held=held) is True
assert out.getvalue().index('P: just us') < out.getvalue().index('## A @ p3') and not held
# The agent can start a P: reply on its own; that is held too
w(h, [codex('p4', 'hi', 'user_message'), codex('p5', 'P: between us')])
with contextlib.redirect_stdout(io.StringIO()):
    assert crew.check(state, 0, set(), held=held) is False
assert len(held) == 2
# A compaction between a P: message and its reply keeps the reply held
held.clear()
w(h, [codex('p6', 'P: quiet one', 'user_message'), codex('p7', '', 'context_compacted'), codex('p8', 'sure')])
with contextlib.redirect_stdout(io.StringIO()):
    assert crew.check(state, 0, set(), held=held) is False
assert len(held) == 3
# SendMessage resuming a stopped seat holds interim finals like a launch
resume = {'type': 'user', 'timestamp': 'x1', 'toolUseResult': {'resumedAgentId': 'demo-resumed'}, 'message': {'content': [
    {'type': 'tool_result', 'tool_use_id': 'R1', 'content': [{'type': 'text',
     'text': '{"success":true,"message":"Resuming agent demo-resumed"}'}]}]}}
rdone = {'type': 'user', 'timestamp': 'x3', 'origin': {'kind': 'task-notification'},
         'message': {'content': '<task-notification>\n<tool-use-id>R1</tool-use-id>\n'}}
q = os.path.join(d, 'r.jsonl')
st = {}
w(q, [resume, claude('x2', 'seats restarted')])
assert read_new(q, 'claude', st) == []
w(q, [rdone, claude('x4', 'verdict')])
assert read_new(q, 'claude', st) == [('x4', False, 'verdict')]
# Newer CLIs: the agent completion carries only <task-id> (the agentId), no <tool-use-id>
alaunch = {'type': 'user', 'timestamp': 'y1', 'toolUseResult': {'isAsync': True, 'agentId': 'demo-agent'}, 'message': {'content': [
    {'type': 'tool_result', 'tool_use_id': 'toolu_X', 'content': [{'type': 'text',
     'text': 'Async agent launched successfully.\nagentId: demo-agent (internal ID)'}]}]}}
anote = '<task-notification>\n<task-id>demo-agent</task-id>\n<status>completed</status>\n'
w(q, [alaunch, claude('y2', 'running'), {'type': 'queue-operation', 'timestamp': 'y3', 'content': anote}])
assert read_new(q, 'claude', st) == []
w(q, [{'type': 'attachment', 'timestamp': 'y3', 'attachment': {'type': 'queued_command', 'prompt': anote}},
      claude('y5', 'report')])
assert read_new(q, 'claude', st) == [('y5', False, 'report')] and not st['pend']
# Reading the watcher's own code is neither a launch nor a completion.
quote = {'type': 'tool_result', 'tool_use_id': 'read',
         'content': 'Async agent launched <task-notification>\n<task-id>job1</task-id>'}
w(q, [dict(launch, timestamp='z1'), {'type': 'user', 'timestamp': 'z2', 'message': {'content': [quote]}},
      claude('z3', 'progress')])
assert read_new(q, 'claude', st) == [] and list(st['pend']) == ['T1|job1']
w(q, [dict(done, timestamp='z4', message={'content': '<task-notification>\n<task-id>job1</task-id>'}),
      claude('z5', 'shell report')])
assert read_new(q, 'claude', st) == [('z5', False, 'shell report')]
monitor = dict(launch, toolUseResult={'taskId': 'monitor1', 'persistent': False, 'timeoutMs': 1800000})
note = '<task-notification>\n<task-id>monitor1</task-id>\n'
w(q, [dict(monitor, timestamp='z6'), dict(done, timestamp='z7', message={'content': note + '<summary>Monitor event</summary><event>one seat exited</event>'}),
      claude('z8', 'one reviewer finished')])
assert read_new(q, 'claude', st) == []
w(q, [dict(done, timestamp='z9', message={'content': note + '<status>completed</status><summary>stream ended</summary>'}),
      claude('za', 'all reviews finished')])
assert read_new(q, 'claude', st) == [('za', False, 'all reviews finished')]
# TaskStop on a background shell never notifies: its result completes the launch
stop = {'type': 'user', 'timestamp': 'zc', 'toolUseResult': {'task_id': 'job1', 'task_type': 'local_bash'},
        'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'S1', 'content': 'stopped'}]}}
w(q, [dict(launch, timestamp='zb'), stop, claude('zd', 'stopped it')])
assert read_new(q, 'claude', st) == [('zd', False, 'stopped it')] and not st['pend']
# Mid-turn user input arrives as a queued_command attachment.
mid = {'type': 'attachment', 'timestamp': 'zf', 'attachment': {'type': 'queued_command', 'prompt': 'status?',
       'origin': {'kind': 'human'}}}
w(q, [dict(launch, timestamp='ze'), mid, claude('zg', 'two seats left')])
assert read_new(q, 'claude', st) == [('zf', True, 'status?'), ('zg', False, 'two seats left')]
print('ok')
