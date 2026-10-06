"""Serial requests that survive navigation and Streamlit reruns."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock


class RequestQueue:
    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chat-request")
        self.lock = Lock()
        self.cancelled = None
        self.future = None

    def cancel(self):
        with self.lock:
            if self.cancelled is None or self.future is None or self.future.done():
                return False
            self.cancelled.set()
            self.future.cancel()
            # A blocking provider call cannot be killed safely. Detach its worker so
            # the corrected prompt does not wait, and prohibit its eventual DB write.
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chat-request")
            return True

    def submit(self, conversations, identifier, messages, request):
        cancelled = Event()
        def run():
            try:
                reply = request()
            except Exception:
                reply = {"role": "assistant", "content": "답변 요청에 실패했습니다. 다시 시도해 주세요.",
                         "sources": [], "error": True}
            with self.lock:
                if not cancelled.is_set() and conversations.load(identifier) is not None:
                    conversations.save(identifier, [*messages, reply])
            return reply
        with self.lock:
            self.cancelled = cancelled
            self.future = self.executor.submit(run)
            return self.future
