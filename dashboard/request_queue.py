"""Serial requests that survive navigation and Streamlit reruns."""
from concurrent.futures import ThreadPoolExecutor


class RequestQueue:
    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chat-request")

    def submit(self, conversations, identifier, messages, request):
        def run():
            try:
                reply = request()
            except Exception:
                reply = {"role": "assistant", "content": "답변 요청에 실패했습니다. 다시 시도해 주세요.",
                         "sources": [], "error": True}
            if conversations.load(identifier) is not None:
                conversations.save(identifier, [*messages, reply])
            return reply
        return self.executor.submit(run)
