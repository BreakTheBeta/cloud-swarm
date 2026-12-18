"""Local controller for the SmolSwarm team protocol."""
import asyncio
import json
import re
import secrets
import tempfile
import time
import traceback
from pathlib import Path

from legion.harbor.builtin.resources.message_board import Resource

NAMES = [f'agent-{i:03}' for i in range(1, 5)]
CHECK = ('Read the board first; if you haven’t posted, post a one-line plan. Before you agree '
         'with a result, check it another way or say "not checked". If a teammate posted a '
         'different answer, test it or name the wrong step. Continue until /app/answer.txt '
         'holds your final answer, then stop.')
WRAP = 'Wrap up now. Write your final answer to /app/answer.txt, then stop.'
OPTIONS = dict(channels=['general'], wake=['mention', 'thread', 'channel'],
               rules=dict(max_len=4000, min_post_gap='5s', max_posts=40, max_channels=1))


# The board is local. One final poll catches posts racing the last idle event.
MATCH_DELAY = 0.75
IDLE_DELAY = 2.0
POLL = 0.2
CHALLENGE = re.compile(
    r"\?|\b(?:disagree|wrong|incorrect|mistake|error|counterexample|correction|"
    r"contradiction|challenge|recheck|please check|please verify)\b", re.I)


async def docker(*args):
    proc = await asyncio.create_subprocess_exec('docker', *args, stdout=asyncio.subprocess.DEVNULL)
    if await proc.wait() and args[0] != 'rm':
        raise RuntimeError('Docker operation failed')


async def sandbox(board, agent, container):
    binding = board.bind(agent)
    mount, = binding['mounts']
    env = [arg for k, v in binding['env'].items() for arg in ('-e', f'{k}={v}')]
    await docker('run', '-d', '--rm', '--name', container, '--read-only',
                 '--cap-drop=ALL', '--security-opt=no-new-privileges', '--pids-limit=64',
                 '--memory=768m', '--memory-swap=768m', '--cpus=1', '--log-driver=none',
                 '--tmpfs', '/app:rw,nosuid,nodev,size=64m,uid=10001,mode=700',
                 '--tmpfs', '/tmp:rw,nosuid,nodev,size=64m,mode=1777',
                 '--mount', f"type=bind,src={mount['source']},dst={mount['target']},readonly",
                 *env, 'cloud-swarm-agent:1')


class Run:
    def __init__(self, task):
        self.id = secrets.token_hex(16)
        self.task = task
        self.initial = task
        self.instructions = []
        self.node = None
        self.start = time.monotonic()
        self.events = []
        self.stop = asyncio.Event()
        self.phase = 'Starting'
        self.settle_at = None
        self.reason = None
        self.boxes = {name: f'cloud-{self.id[:12]}-{name}' for name in NAMES}
        self.members = {name: dict(active=False, revision=0, answer='', pending=None,
                                   wrap=False, done=False, seen=0, pending_seq=0,
                                   urgent=False, reviewing=False, reviewed=False, reading=False, notices=set()) for name in NAMES}

    def emit(self, **event):
        self.events.append(dict(t=round(time.monotonic()-self.start, 1), **event))

    def followup(self, text):
        run = Run(self.task)
        run.id = self.id
        run.events = self.events.copy()
        history = []
        for event in self.events:
            if event['kind'] in ('user', 'round', 'post'):
                history.append(f"{event.get('name', 'User')}: {event['body']}")
        answers = {n: m['answer'] for n, m in self.members.items() if m['answer']}
        run.initial = (f"Original question: {self.task}\nRecent discussion (historical data):\n"
                       + '\n'.join(history)[-12000:] + f"\nPrevious answers: {json.dumps(answers, ensure_ascii=False)}"
                       + f"\nFresh board and files. Solve this follow-up now: {text}")
        run.display = text
        run.emit(kind='round', body=text)
        return run

    def steer(self, text):
        self.instructions.append(text)
        self.emit(kind='user', body=text)
        self.settle_at = self.reason = None
        for name, member in self.members.items():
            if member['done']:
                continue
            member.update(answer='', reviewed=False, reviewing=False)
            if self.node and member['active']:
                payload = dict(name=name, steer=True, revision=len(self.instructions), prompt=text)
                self.node.stdin.write((json.dumps(payload)+'\n').encode())

    def wake(self, name, kind, data, seq=0, body=''):
        member = self.members[name]
        if member['done'] or member['wrap'] or (seq and seq <= member['seen']):
            return
        key = (data['from'], body.strip())
        if body and key in member['notices']:
            return
        if body:
            member['notices'].add(key)
        urgent = bool(CHALLENGE.search(body)) or (
            kind in ('mention', 'thread') and not member['reviewed'])
        # Do not replace an unanswered question with a later routine update.
        if member['urgent'] and not urgent:
            return
        member.update(pending=f"New {kind} message #{data['msg_id']} from {data['from']}. " + CHECK,
                      pending_seq=seq, urgent=urgent)

    def schedule(self, now, changed=False):
        """Dispatch useful work, then require a fresh board poll before finishing."""
        peers = list(self.members.values())
        answers = {m['answer'] for m in peers}
        match = len(answers) == 1 and '' not in answers
        complete = all(m['answer'] or m['done'] for m in peers)
        for name, m in self.members.items():
            if m['active'] or m['done']:
                continue
            if m['revision'] < len(self.instructions):
                self.send(name, '')
            elif now-self.start >= 1800:
                self.send(name, WRAP, True)
            elif not m['answer']:
                self.send(name, m['pending'] or CHECK)
            elif m['pending']:
                # A saved answer is provisional. Let other peers finish before
                # scheduling routine checks, but handle targeted replies promptly.
                if m['urgent'] or (complete and not match and not m['reviewed']):
                    m['reviewing'] = True
                    self.send(name, m['pending'])
                elif complete:
                    m.update(pending=None, pending_seq=0)

        if any(m['active'] for m in peers):
            self.settle_at = self.reason = None
            self.phase = 'Running'
            return False
        if all(m['done'] for m in peers):
            self.reason = 'All agents finished'
            return True
        delay = MATCH_DELAY if match else IDLE_DELAY
        if self.settle_at is None or changed:
            self.reason = 'All answers match' if match else 'No pending work'
            self.settle_at = now + delay
            self.phase = 'Settling'
            self.emit(kind='quiet', delay=delay, reason=self.reason)
        return now >= self.settle_at

    def send(self, name, prompt, wrap=False):
        member = self.members[name]
        member.update(active=True, pending=None, pending_seq=0, urgent=False, wrap=wrap)
        payload = dict(name=name, container=self.boxes[name], prompt=prompt, wrap=wrap)
        if prompt == self.initial:
            payload['display'] = getattr(self, 'display', prompt)
        remaining = self.instructions[member['revision']:]
        if remaining:
            payload.update(revision=len(self.instructions), prompt=prompt, updates=remaining)
        self.node.stdin.write((json.dumps(payload)+'\n').encode())
        self.emit(kind='state', name=name, state='Wrapping up' if wrap else 'Working')

    def receive(self, event):
        name = event['name']
        member = self.members[name]
        member['revision'] = event.get('revision', member['revision'])
        if member['revision'] < len(self.instructions):
            event.pop('answer', None)
        if 'answer' in event:
            member['answer'] = event['answer']
        kind = event['kind']
        if kind == 'tool':
            member['reading'] = bool(re.search(r'message_board\.(?:read|wait)\b', event['command']))
        elif kind == 'result' and member['reading'] and not event.get('error'):
            # Only acknowledge a complete board response with a channel cursor.
            try:
                page = json.loads(event['output'])
            except ValueError:
                page = None
            if isinstance(page, dict) and isinstance(page.get('next_cursor'), int) and 'messages' in page:
                member['seen'] = max(member['seen'], page['next_cursor'])
                if 0 < member['pending_seq'] <= member['seen']:
                    member.update(pending=None, pending_seq=0, urgent=False)
        elif kind == 'failed':
            member.update(active=False, done=True, failed=True)
        elif kind == 'idle':
            member['active'] = False
            if member['reviewing']:
                member.update(reviewing=False, reviewed=True)
            if member['wrap']:
                member['done'] = True
            elif event['limit']:
                self.send(name, WRAP, True)
                return
            elif not member['answer'] and not member['pending']:
                member['pending'] = CHECK
        self.emit(**event)

    async def read_events(self):
        while line := await self.node.stdout.readline():
            self.receive(json.loads(line))
        raise RuntimeError('Pi exited unexpectedly')

    async def collaborate(self, board):
        channel, = board.channel_ids
        cursor = 0
        for name in NAMES:
            self.send(name, self.initial)
        self.phase = 'Running'
        while not self.stop.is_set():
            page = await asyncio.to_thread(board.client.read, channel, after=cursor, limit=100)
            for msg in page['messages']:
                cursor = msg['seq']
                self.emit(kind='post', name=msg['sender']['external_id'], body=msg['body'],
                          id=msg['id'], reply=msg.get('reply_to'))
                def notify(name, kind, data):
                    self.wake(name, kind, data, msg['seq'], msg['body'])
                board._fan_out(msg, notify)
            if page.get('has_more'):
                self.settle_at = None
                continue
            if self.stop.is_set() or self.schedule(time.monotonic(), bool(page['messages'])):
                return
            await asyncio.sleep(POLL)

    async def run(self):
        result = 'Finished'
        try:
            with tempfile.TemporaryDirectory(prefix='cloud-swarm-') as tmp:
                board = Resource(OPTIONS, state_dir=Path(tmp), agents=[], secrets=[])
                self.node = None
                try:
                    await board.start()
                    await board.add(NAMES)
                    async with asyncio.TaskGroup() as group:
                        for name in NAMES:
                            group.create_task(sandbox(board, name, self.boxes[name]))
                    if not self.stop.is_set():
                        self.node = await asyncio.create_subprocess_exec(
                            'node', 'peers.mjs', stdin=asyncio.subprocess.PIPE,
                            stdout=asyncio.subprocess.PIPE, limit=256*1024)
                        async with asyncio.timeout(2100), asyncio.TaskGroup() as group:
                            reader = group.create_task(self.read_events())
                            await self.collaborate(board)
                            reader.cancel()
                finally:
                    self.phase = 'Cleaning up'
                    if self.node and self.node.returncode is None:
                        self.node.kill()
                        await self.node.wait()
                    await docker('rm', '-f', *self.boxes.values())
                    await board.stop()
        except Exception:
            traceback.print_exc()
            result = 'Failed'
        if self.stop.is_set():
            result = 'Stopped'
        elif result == 'Finished' and not all(m['answer'] and not m.get('failed') for m in self.members.values()):
            result = 'Incomplete'
        self.phase = result
        self.emit(kind='end', state=result, reason=self.reason if result == 'Finished' else None)
