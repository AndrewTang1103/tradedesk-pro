"""测试用的假 tkinter：只记录调用，不画东西。"""
CALLS = []
class _W:
    def __init__(self, *a, **k): self.kw = k; self.children = []; self.binds = {}; CALLS.append((type(self).__name__, k.get('text')))
    def __getattr__(self, n):
        def f(*a, **k): return 0
        return f
    def pack(self, **k): return None
    def grid(self, **k): return None
    def bind(self, ev, fn): self.binds[ev] = fn
    def after(self, ms, fn=None): return 1
    def winfo_fpixels(self, x): return 144.0
    def winfo_reqheight(self): return 120
    def winfo_width(self): return 600
    def winfo_children(self): return []
    def create_image(self, *a, **k): return 1
    def create_text(self, *a, **k): return 2
    def create_rectangle(self, *a, **k): return 3
    def create_window(self, *a, **k): return 4
class Tk(_W): pass
class Frame(_W): pass
class Label(_W): pass
class Canvas(_W): pass
class Button(_W): pass
class Checkbutton(_W): pass
class LabelFrame(_W): pass
class BooleanVar:
    def __init__(self, value=False): self.v = value
    def get(self): return self.v
class PhotoImage(_W): pass
