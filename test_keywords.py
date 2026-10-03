import unittest

from storage.keywords import extract_keywords, file_keywords, keyword_overlap, keywords_for_chunks


class KeywordTests(unittest.TestCase):
    def test_person_query_keeps_name_and_excludes_request_words(self):
        keywords = extract_keywords("가상인물에 대해서 알려줘")
        self.assertIn("가상인물", keywords)
        self.assertNotIn("대해서", keywords)
        self.assertNotIn("알려줘", keywords)

    def test_extracts_person_and_topic_without_filename(self):
        keywords = extract_keywords("민수와 함께 로봇 동아리 발표를 준비했다.")
        self.assertIn("민수", keywords)
        self.assertIn("로봇", keywords)
        self.assertIn("동아리", keywords)

    def test_file_keywords_cover_all_of_its_chunks(self):
        keywords = keywords_for_chunks([
            {"text": "오전에는 수학 시험을 준비했다."},
            {"text": "민수와 점심에 진로 상담을 했다."},
        ])
        self.assertTrue(keyword_overlap("민수에 대해 알려줘", keywords))
        self.assertTrue(keyword_overlap("진로 상담 내용", keywords))
        self.assertFalse(keyword_overlap("바닷가 여행", keywords))

    def test_persisted_file_keywords_include_filename_and_all_chunks(self):
        keywords = file_keywords("meetings/mentor-notes.md", [
            {"text": "지연과 대학 진학에 대해 상담했다."},
            {"text": "장학금 신청 일정을 정리했다."},
        ])
        self.assertTrue(keyword_overlap("mentor 노트", keywords))
        self.assertTrue(keyword_overlap("지연에 대해", keywords))
        self.assertTrue(keyword_overlap("장학금 일정", keywords))


if __name__ == "__main__":
    unittest.main()
