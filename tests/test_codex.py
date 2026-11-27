import json
import tempfile
import unittest
from pathlib import Path

from focus.codex import CodexObserver, DEFAULT_TYPES


def record(kind, payload, at='2026-10-27T10:00:00Z'):
    return (json.dumps({'timestamp': at, 'type': kind, 'payload': payload}, ensure_ascii=False)+'\n').encode()


class CodexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.logs = self.root/'logs'
        self.logs.mkdir()
        self.log = self.logs/'session.jsonl'
        self.config = {'sources':[{'id':'test','label':'测试','path':str(self.logs)}]}
        self.db = self.root/'codex.sqlite3'
        self.observer = CodexObserver(self.db,self.config)
        self.append(record('session_meta',{'id':'session-1','cwd':'/project','source':'cli'}))

    def tearDown(self):
        self.temp.cleanup()

    def append(self, data):
        with self.log.open('ab') as f:
            f.write(data)

    def rows(self):
        with self.observer.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM events ORDER BY id')]

    def test_partial_restart_and_exact_original_bytes(self):
        message = record('event_msg',{'type':'user_message','message':'中文\n第二行'})
        self.append(message[:19]); self.observer.collect()
        first = self.rows()
        self.assertEqual(len(first),1)
        self.observer = CodexObserver(self.db,self.config)
        self.append(message[19:]); self.observer.collect(); self.observer.collect()
        rows=self.rows()
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1]['raw'],message)
        self.assertEqual(rows[1]['byte_offset'],len(first[0]['raw']))
        self.assertEqual(self.observer.status()['sources'][0]['bytes_read'],0)

    def test_injection_duplicate_representations_and_steering_turn(self):
        self.append(record('event_msg',{'type':'task_started','turn_id':'turn-a'}))
        self.append(record('response_item',{'type':'message','role':'user','content':[{'type':'input_text','text':'<environment_context>secret context</environment_context>'}]}))
        for text in ['开始工作','补充要求','补充要求']:
            self.append(record('response_item',{'type':'message','role':'user','content':[{'type':'input_text','text':text}]}))
            self.append(record('event_msg',{'type':'item_completed','turn_id':'turn-a','item':{'type':'UserMessage','id':text+str(self.log.stat().st_size),'content':[{'type':'text','text':text}]}}))
        self.append(record('response_item',{'type':'message','role':'assistant','id':'m1','phase':'commentary','content':[{'type':'output_text','text':'正在检查'}]}))
        self.append(record('event_msg',{'type':'item_completed','turn_id':'turn-a','item':{'type':'AgentMessage','id':'m1','phase':'commentary','content':[{'type':'Text','text':'正在检查'}]}}))
        self.append(record('event_msg',{'type':'task_complete','turn_id':'turn-a','last_agent_message':'done'}))
        self.append(record('response_item',{'type':'message','role':'assistant','content':[{'type':'output_text','text':'未知 phase'}]}))
        self.observer.collect()
        file=self.observer.threads()['items'][0]
        events=self.observer.events(file['id'],DEFAULT_TYPES)['items']
        self.assertEqual([e['preview'] for e in events],['开始工作','补充要求','补充要求','正在检查'])
        self.assertTrue(all(e['turn_id']=='turn-a' for e in events))
        all_events=self.observer.events(file['id'],raw=True)['items']
        self.assertEqual(len(all_events),len(self.rows()))
        self.assertIsNone(all_events[-1]['turn_id'])
        self.assertEqual(all_events[-1]['category'],'assistant')

    def test_mixed_user_provenance_and_unknown_types(self):
        self.append(record('response_item',{'type':'message','role':'user','content':[{'text':'injected'},{'text':'real input'}],
            'internal_chat_message_metadata_passthrough':{'turn_id':'explicit','content_item_kinds':['environments.environment_context','user.text']}}))
        self.append(record('future_event',{'novel':{'preserved':True}},None))
        self.append(b'not-json\n')
        self.observer.collect()
        rows=self.rows()
        self.assertEqual(rows[1]['preview'],'real input')
        self.assertEqual(rows[1]['turn_id'],'explicit')
        self.assertEqual(rows[2]['category'],'other')
        self.assertIsNone(rows[2]['timestamp'])
        self.assertEqual(rows[3]['category'],'invalid')
        self.assertEqual(rows[3]['raw'],b'not-json\n')

    def test_pagination_long_output_and_incremental_watermark(self):
        for i in range(122):
            self.append(record('event_msg',{'type':'user_message','message':str(i)},f'2026-10-27T10:{i//60:02}:{i%60:02}Z'))
        long_output='输出'*20000
        self.append(record('response_item',{'type':'function_call_output','output':long_output}))
        self.observer.collect()
        file=self.observer.threads()['items'][0]['id']
        ids=[]; cursor=None
        while True:
            page=self.observer.events(file,raw=True,cursor=cursor)
            ids.extend(e['id'] for e in page['items']);cursor=page['next_cursor']
            if not cursor:break
        self.assertEqual(len(ids),124); self.assertEqual(len(set(ids)),124)
        tool=self.rows()[-1]
        text='';offset=0
        while True:
            d=self.observer.detail(tool['id'],'text',offset);text+=d['content'];offset=d['next_offset']
            if offset is None:break
        self.assertEqual(text,long_output)
        watermark=self.observer.events(file,DEFAULT_TYPES)['watermark']
        self.append(record('event_msg',{'type':'user_message','message':'late arrival'},'2026-10-27T09:00:00Z'))
        self.observer.collect()
        new=self.observer.events(file,DEFAULT_TYPES,after=watermark)
        self.assertEqual([e['preview'] for e in new['items']],['late arrival'])
        self.assertEqual(self.observer.events(file,DEFAULT_TYPES,after=new['watermark'])['items'],[])

    def test_source_failure_and_truncation_keep_original_history(self):
        self.observer.collect();original=self.rows()[0]['raw']
        self.log.write_bytes(record('short',{}))
        self.observer.collect()
        rows=self.rows()
        self.assertEqual(len(rows),2);self.assertEqual(rows[0]['raw'],original)
        self.assertEqual(rows[1]['generation'],1)
        self.log.unlink();self.logs.rmdir()
        self.observer.collect()
        self.assertIsNotNone(self.observer.status()['sources'][0]['error'])

    def test_no_completion_inferred_from_quiet_log(self):
        self.append(record('event_msg',{'type':'task_started','turn_id':'still-running'}))
        self.observer.collect();self.observer.collect()
        with self.observer.connect() as db:
            state=json.loads(db.execute('SELECT state FROM files').fetchone()[0])
        self.assertEqual(state['turn_id'],'still-running')

    def test_embedded_parent_metadata_does_not_replace_thread_identity(self):
        self.append(record('session_meta',{'id':'parent-thread','cwd':'/parent','source':'cli'}))
        self.observer.collect()
        thread=self.observer.threads()['items'][0]
        self.assertEqual(thread['session_id'],'session-1')
        self.assertEqual(thread['project'],'/project')

    def test_late_phase_and_legacy_message_are_one_visible_message(self):
        self.append(record('event_msg',{'type':'task_started','turn_id':'t'}))
        self.append(record('event_msg',{'type':'agent_message','message':'完成'}))
        self.observer.collect()
        file=self.observer.threads()['items'][0]['id']
        watermark=self.observer.events(file,DEFAULT_TYPES)['watermark']
        self.append(record('response_item',{'type':'message','role':'assistant','phase':'final_answer','content':[{'text':'完成'}]}))
        self.observer.collect()
        events=self.observer.events(file,DEFAULT_TYPES,after=watermark)['items']
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['category'],'final_answer')
        self.assertEqual(len(self.observer.events(file,None)['items']),3)

    def test_transaction_failure_does_not_advance_checkpoint(self):
        from unittest.mock import patch
        self.observer.collect()
        before=self.observer.status()['sources'][0]['stored_bytes']
        self.append(record('event_msg',{'type':'user_message','message':'atomic'}))
        original=self.observer._insert
        def fail(*args):
            original(*args)
            raise ValueError('simulated failure before checkpoint commit')
        with patch.object(self.observer,'_insert',side_effect=fail):
            self.observer.collect()
        self.assertEqual(self.observer.status()['sources'][0]['stored_bytes'],before)
        self.assertEqual(len(self.rows()),1)
        self.observer.collect()
        self.assertEqual(len(self.rows()),2)

    def test_threads_paginate_by_activity_without_losing_ties(self):
        with self.observer.connect() as db:
            for i in range(120):
                db.execute('INSERT INTO files(source_id,path,session_id,latest) VALUES(?,?,?,?)',('test',str(i),str(i),i//2))
        first=self.observer.threads();second=self.observer.threads(before=first['next_before'])
        self.assertEqual(len(first['items']),100)
        self.assertEqual(len(second['items']),20)
        self.assertEqual(len({r['id'] for r in first['items']+second['items']}),120)


if __name__=='__main__':
    unittest.main()
