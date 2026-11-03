import ast
from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest


class PromptControlsTests(unittest.TestCase):
    def test_project_outage_keeps_controls_and_input_visible(self):
        tree = ast.parse(Path('dashboard/app.py').read_text())
        function = next(node for node in tree.body
                        if isinstance(node, ast.FunctionDef)
                        and node.name == 'render_request_settings')
        source = '''
import streamlit as st
from urllib.error import HTTPError
busy = False
model_ids = ['test-model']
selected_model = 'test-model'
valid_model = True
catalog = {}
def project_api(*args, **kwargs):
    raise OSError('backend unavailable')
'''
        source += ast.unparse(function)
        source += '''
with st.container(key='prompt_composer'):
    render_request_settings('test')
    st.chat_input('Message', accept_file='multiple')
'''
        app = AppTest.from_string(source).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.selectbox[0].options, ['test-model'])
        self.assertEqual(app.radio[0].options, ['Plan', 'Build'])
        self.assertEqual(len(app.chat_input), 1)
        self.assertEqual(len(app.warning), 1)


if __name__ == '__main__':
    unittest.main()
