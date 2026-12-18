import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from swarm import NAMES, OPTIONS, Resource, Run, sandbox, docker


class OriginTests(unittest.TestCase):
    def test_loopback_by_default(self):
        from app import allowed_origins
        self.assertEqual(set(allowed_origins(None)), {'localhost:8791', '127.0.0.1:8791'})

    def test_optional_https_origin(self):
        from app import allowed_origins
        origin = 'https://swarm.example.org:8503'
        self.assertEqual(allowed_origins(origin + '/')['swarm.example.org:8503'], origin)
        for invalid in ('http://example.org', 'https://example.org/path', 'https://user@example.org'):
            with self.assertRaises(ValueError):
                allowed_origins(invalid)


class PeerTests(unittest.TestCase):
    def test_independent_answers(self):
        run = Run('Test')
        for i,name in enumerate(NAMES):
            run.receive(dict(name=name, kind='idle', answer=str(i), limit=False))
        self.assertEqual([m['answer'] for m in run.members.values()], ['0','1','2','3'])
        run.wake(NAMES[1], 'mention', {'msg_id': 1, 'from': NAMES[0]})
        self.assertIn('mention', run.members[NAMES[1]]['pending'])
        self.assertIsNone(run.members[NAMES[0]]['pending'])

    def test_missing_answer(self):
        run = Run('Test')
        run.receive(dict(name=NAMES[0], kind='idle', answer='', limit=False))
        self.assertIn('Read the board', run.members[NAMES[0]]['pending'])


class Integration(unittest.IsolatedAsyncioTestCase):
    async def test_native_board(self):
        run = Run('test')
        a,b = NAMES[:2]
        async def command(name,*args):
            p = await asyncio.create_subprocess_exec('docker','exec',run.boxes[name],*args,
                                                       stdout=asyncio.subprocess.PIPE)
            out,_ = await p.communicate()
            self.assertEqual(p.returncode,0)
            return out.decode()
        async def tool(name, action, **params):
            return json.loads(await command(name, 'legion-tool','message_board.'+action,
                                            '--json',json.dumps(params)))
        with tempfile.TemporaryDirectory() as tmp:
            board = Resource(OPTIONS,state_dir=Path(tmp),agents=[],secrets=[])
            try:
                await board.start()
                await board.add([a,b])
                for name in [a,b]:
                    await sandbox(board,name,run.boxes[name])
                await command(a,'bash','-c','echo "Check @agent-002" > /tmp/msg.txt')
                await command(b,'bash','-c','test ! -e /tmp/msg.txt && test ! -w /usr && test ! -e /var/run/docker.sock')
                pending = asyncio.create_task(tool(b,'wait',unread=True,timeout=8))
                await asyncio.sleep(.7)
                msg = await tool(a,'post',path='/tmp/msg.txt')
                posted = (await pending)['messages'][0]
                self.assertEqual(posted['id'],msg['id'])
                self.assertEqual((await tool(b,'read',unread=True))['messages'],[])
                board._fan_out(posted,run.wake)
                self.assertIn('mention',run.members[b]['pending'])
                reply = await tool(b,'post',text='Verified',reply_to=msg['id'])
                self.assertEqual(reply['reply_to'],msg['id'])
                self.assertEqual((await tool(a,'read'))['messages'][-1]['body'],'Verified')
            finally:
                await docker('rm','-f',run.boxes[a],run.boxes[b])
                await board.stop()

class Streams(unittest.IsolatedAsyncioTestCase):
    async def test_resume_between_deltas_and_execution(self):
        from app import stream_events
        run = Run('sample')
        run.receive(dict(kind='delta', name=NAMES[0], text='ab', turn=1, index=0))
        run.receive(dict(kind='delta', name=NAMES[1], text='cd', turn=1, index=0))
        first = await anext(stream_events(run, 0))
        self.assertTrue(first.startswith('id: 2\n'))
        run.receive(dict(kind='tool', name=NAMES[0], tool='bash', command='pwd'))
        run.emit(kind='end', state='Stopped')
        remaining = [chunk async for chunk in stream_events(run, 2)]
        self.assertEqual(len(remaining), 1)
        self.assertTrue(remaining[0].startswith('id: 4\n'))
        data = json.loads(remaining[0].split('data: ',1)[1])
        self.assertEqual([e['kind'] for e in data['events']], ['tool','end'])


class AutoStop(unittest.TestCase):
    def setUp(self):
        from unittest.mock import Mock
        self.run_state = Run('Check')
        self.run_state.node = Mock()
        self.t = self.run_state.start
        for peer in self.run_state.members.values():
            peer['answer'] = '7.5'
        self.peer = self.run_state.members[NAMES[0]]
        self.msg = {'msg_id': 1, 'from': NAMES[1]}

    def test_matching_answers_skip_chatter(self):
        r = self.run_state
        r.wake(NAMES[0], 'channel', self.msg, 1, 'I got 7.5 too')
        self.assertFalse(r.schedule(self.t))
        self.assertFalse(r.schedule(self.t+.5))
        self.assertTrue(r.schedule(self.t+.8))
        r.node.stdin.write.assert_not_called()

    def test_late_objection_reopens_work(self):
        r = self.run_state
        r.schedule(self.t)
        r.wake(NAMES[0], 'channel', self.msg, 1, 'Counterexample: x=0')
        self.assertFalse(r.schedule(self.t+1, True))
        self.assertTrue(self.peer['active'])
        self.assertFalse(r.schedule(self.t+5))
        self.assertIsNone(r.settle_at)

    def test_read_notice_does_not_wake_twice(self):
        r = self.run_state
        r.wake(NAMES[0], 'mention', self.msg, 1, 'Check this?')
        r.receive(dict(name=NAMES[0], kind='tool', command='legion-tool message_board.read'))
        r.receive(dict(name=NAMES[0], kind='result', output='{"messages":[],"next_cursor":1}'))
        r.schedule(self.t)
        self.assertFalse(self.peer['active'])

    def test_disagreement_and_new_post(self):
        r = self.run_state
        self.peer['answer'] = '8'
        r.schedule(self.t)
        self.assertFalse(r.schedule(self.t+1.9, True))
        self.assertFalse(r.schedule(self.t+2.5))
        self.assertTrue(r.schedule(self.t+4))
        self.assertEqual(self.peer['answer'], '8')

    def test_missing_or_busy_peer_blocks_stop(self):
        r = self.run_state
        self.peer['answer'] = ''
        self.assertFalse(r.schedule(self.t))
        self.assertTrue(self.peer['active'])
        self.peer['answer'] = '7.5'
        self.assertFalse(r.schedule(self.t+20))
        self.assertIsNone(r.settle_at)


class Conversation(unittest.TestCase):
    def test_steer_racing_idle(self):
        from unittest.mock import Mock
        run = Run('Initial task')
        run.node = Mock()
        name = NAMES[0]
        run.send(name, run.initial)
        run.steer('Change the calculation')
        run.receive(dict(kind='idle', name=name, revision=0, limit=False, answer='old'))
        self.assertFalse(run.members[name]['answer'])
        run.schedule(run.start+1)
        sent = [json.loads(c.args[0]) for c in run.node.stdin.write.call_args_list]
        self.assertTrue(sent[1]['steer'])
        self.assertEqual(sent[2]['updates'], ['Change the calculation'])
        run.receive(dict(kind='idle', name=name, revision=1, limit=False, answer='new'))
        self.assertEqual(run.members[name]['answer'], 'new')

    def test_followup_keeps_discussion(self):
        run = Run('Original question')
        run.emit(kind='post',name=NAMES[0],body='Calculation')
        run.members[NAMES[0]]['answer'] = '36'
        run.emit(kind='end',state='Finished')
        second = run.followup('Add one')
        self.assertEqual(run.id, second.id)
        self.assertEqual(run.events, second.events[:-1])
        self.assertEqual(second.events[-1]['kind'], 'round')
        for text in ('Original question','Calculation','36','Add one'):
            self.assertIn(text,second.initial)
        self.assertTrue(all(not peer['answer'] for peer in second.members.values()))
