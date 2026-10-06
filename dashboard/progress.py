from threading import Lock
from time import monotonic


class Progress:
    def __init__(self):
        self.started = monotonic()
        self.lock = Lock()
        self.events = []
        self.update('요청을 서버로 전송 중')

    def update(self, message):
        with self.lock:
            if not self.events or self.events[-1][1] != message:
                self.events.append((int(monotonic()-self.started),message))
                self.events = self.events[-100:]

    def snapshot(self):
        with self.lock:
            return int(monotonic()-self.started), list(self.events)
