import tempfile
import unittest
from pathlib import Path

from dashboard.conversations import Conversations, conversation_title


class TitleTests(unittest.TestCase):
    def test_topic_and_intent(self):
        self.assertEqual(conversation_title('blog-automation에 대해서 알려줘'), 'blog-automation 설명')
        self.assertEqual(conversation_title('blog-automation 실행시켜봐'), 'blog-automation 실행')
        self.assertEqual(conversation_title('최근 자료 요약해줘'), '최근 자료 요약')
        self.assertEqual(conversation_title('가은에 대해서 알려줘'), '가은 설명')
        self.assertLessEqual(len(conversation_title('긴 질문 ' * 30)), 40)

    def test_followup_keeps_opening_topic(self):
        with tempfile.TemporaryDirectory() as root:
            store = Conversations(Path(root)/'chat.db')
            messages = [{'role':'user','content':'blog-automation에 대해서 알려줘'}]
            identifier = store.create('study',messages)
            store.save(identifier,messages+[{'role':'user','content':'테스트 실행해줘'}])
            self.assertEqual(store.load(identifier)['title'],'blog-automation 설명')
