import json
import unittest

from app.runner import Runner


class RunnerOutputTests(unittest.TestCase):
    def test_only_final_assistant_turn_is_returned(self):
        events = [
            {'type':'text','part':{'messageID':'first','id':'a','text':'Checking files'}},
            {'type':'tool_use','part':{'output':'private source code'}},
            {'type':'text','part':{'messageID':'last','id':'b','text':'\u001b[0mServer started.'}},
            {'type':'text','part':{'messageID':'last','id':'c','text':'http://localhost:8765'}},
            {'type':'step_finish','part':{}},
        ]
        output = 'diagnostic noise\n'+'\n'.join(json.dumps(e) for e in events)
        self.assertEqual(Runner.final_reply(output), 'Server started.\n\nhttp://localhost:8765')

    def test_missing_text_does_not_expose_raw_log(self):
        self.assertEqual(Runner.final_reply('raw terminal output\nnull\n{}'), '')
