"""One-shot correlation of submitted text with a named player's log echo."""
import time
from collections import deque
class EchoTracker:
    def __init__(self,clock=time.monotonic):self.clock=clock;self.entries=deque(maxlen=32)
    def clear(self):self.entries.clear()
    def record(self,channel,translated,original):self.entries.append((self.clock()+10,channel,translated.strip(),original))
    def match(self,row,own_name):
        now=self.clock()
        while self.entries and self.entries[0][0]<now:self.entries.popleft()
        if not own_name.strip() or row.get('name','')!=own_name.strip():return None
        for item in self.entries:
            if item[1]==row.get('channel') and item[2]==row.get('text','').strip():
                self.entries.remove(item);return item[3]
        return None
