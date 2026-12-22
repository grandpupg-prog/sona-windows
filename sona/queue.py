"""منطق قائمة التشغيل: خلط وتكرار وتنقل. نقي وقابل للاختبار من غير Qt."""
import random

REPEAT_OFF = "off"
REPEAT_ALL = "all"
REPEAT_ONE = "one"
REPEAT_STOP_AFTER = "stop_after"
REPEAT_CYCLE = [REPEAT_OFF, REPEAT_ALL, REPEAT_ONE, REPEAT_STOP_AFTER]
REPEAT_LABELS = {
    REPEAT_OFF: "التكرار: مقفول",
    REPEAT_ALL: "التكرار: الكل",
    REPEAT_ONE: "التكرار: أغنية واحدة",
    REPEAT_STOP_AFTER: "إيقاف بعد الحالية",
}


class PlayQueue:
    def __init__(self, paths=None, index=-1):
        self.paths = list(paths or [])
        self.index = index if 0 <= index < len(self.paths) else (
            0 if self.paths else -1)
        self.shuffle = False
        self.repeat = REPEAT_OFF
        self._order = list(range(len(self.paths)))  # ترتيب التشغيل الفعلي
        self._pos = self._order.index(self.index) if self.index >= 0 else -1
        self._rng = random.Random()

    # ---------- بناء القائمة ----------
    def set_queue(self, paths, start_index=0):
        self.paths = list(paths)
        self.index = start_index if 0 <= start_index < len(self.paths) else (
            0 if self.paths else -1)
        self._rebuild_order()
        return self.current()

    def _rebuild_order(self):
        self._order = list(range(len(self.paths)))
        if self.shuffle and self.index >= 0:
            rest = [i for i in self._order if i != self.index]
            self._rng.shuffle(rest)
            self._order = [self.index] + rest
            self._pos = 0
        else:
            self._pos = self._order.index(self.index) if self.index >= 0 else -1

    def set_shuffle(self, on):
        self.shuffle = bool(on)
        self._rebuild_order()

    def cycle_repeat(self):
        i = REPEAT_CYCLE.index(self.repeat)
        self.repeat = REPEAT_CYCLE[(i + 1) % len(REPEAT_CYCLE)]
        return self.repeat

    # ---------- التنقل ----------
    def current(self):
        if 0 <= self.index < len(self.paths):
            return self.paths[self.index]
        return None

    def _goto_pos(self, pos):
        if not self._order:
            return None
        self._pos = pos % len(self._order)
        self.index = self._order[self._pos]
        return self.current()

    def next(self, auto=False):
        """الأغنية التالية. auto=True يعني الأغنية خلصت لوحدها
        (هنا التكرار بيفرق)، وFalse يعني المستخدم دوس التالي."""
        if not self.paths:
            return None
        if auto and self.repeat == REPEAT_ONE:
            return self.current()
        if auto and self.repeat == REPEAT_STOP_AFTER:
            return None
        if self._pos + 1 < len(self._order):
            return self._goto_pos(self._pos + 1)
        # آخر القائمة
        if auto and self.repeat != REPEAT_ALL:
            return None
        return self._goto_pos(0)

    def previous(self):
        if not self.paths:
            return None
        if self._pos > 0:
            return self._goto_pos(self._pos - 1)
        return self._goto_pos(len(self._order) - 1)

    # ---------- تعديل القائمة ----------
    def add(self, path):
        self.paths.append(path)
        self._order.append(len(self.paths) - 1)
        if self.index < 0:
            self.index = 0
            self._pos = 0

    def play_next(self, path):
        """يحط الأغنية بعد الحالية على طول في ترتيب التشغيل."""
        self.paths.append(path)
        new_idx = len(self.paths) - 1
        if self.index < 0:
            self.index = new_idx
            self._order = [new_idx]
            self._pos = 0
        else:
            self._order.insert(self._pos + 1, new_idx)

    def remove_at(self, queue_pos):
        """يحذف من القائمة بموضعها في ترتيب التشغيل المعروض."""
        if not (0 <= queue_pos < len(self._order)):
            return None
        removed_idx = self._order.pop(queue_pos)
        removed = self.paths.pop(removed_idx)
        self._order = [i - 1 if i > removed_idx else i for i in self._order]
        if removed_idx == self.index:
            if self._order:
                self._pos = min(queue_pos, len(self._order) - 1)
                self.index = self._order[self._pos]
            else:
                self.index = -1
                self._pos = -1
        else:
            if removed_idx < self.index:
                self.index -= 1
            self._pos = self._order.index(self.index) if self.index >= 0 else -1
        return removed

    def move(self, queue_pos, delta):
        """ينقل عنصر في ترتيب التشغيل فوق/تحت."""
        target = queue_pos + delta
        if not (0 <= queue_pos < len(self._order)
                and 0 <= target < len(self._order)):
            return False
        self._order[queue_pos], self._order[target] = \
            self._order[target], self._order[queue_pos]
        self._pos = self._order.index(self.index) if self.index >= 0 else -1
        return True

    def ordered_paths(self):
        return [self.paths[i] for i in self._order]

    def current_queue_pos(self):
        return self._pos
