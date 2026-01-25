import os
import time
import threading

class NorthstarWatcher:
    def __init__(self, file_path, callback, debounce_interval=0.5):
        self.file_path = file_path
        self.callback = callback
        self.debounce_interval = debounce_interval
        self._thread = None
        self._stop_event = threading.Event()

    def start(self):
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join()

    def _get_mtime(self):
        try:
            if os.path.exists(self.file_path):
                return os.path.getmtime(self.file_path)
        except (OSError, FileNotFoundError):
            pass
        return None

    def _run(self):
        last_mtime = self._get_mtime()
        callback_at = None
        
        while not self._stop_event.is_set():
            current_mtime = self._get_mtime()

            if current_mtime is not None and current_mtime != last_mtime:
                last_mtime = current_mtime
                callback_at = time.monotonic() + self.debounce_interval
            elif current_mtime is None and last_mtime is not None:
                last_mtime = None

            if callback_at and time.monotonic() >= callback_at:
                self.callback(self.file_path)
                callback_at = None
                
            time.sleep(0.005)