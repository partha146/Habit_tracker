"""
Habit Tracker Desktop App  –  v3
• Two tabs: Good Habits + Mood  |  Bad Habits (red chart)
• No-flicker cell toggle + mood toggle
• Filled-area mood graph (same style as daily progress)
• Graph x-axis aligns with date columns
• Borderless maximised window; taskbar/alt-tab via WS_EX_APPWINDOW
"""

import tkinter as tk
from tkinter import messagebox, simpledialog
import json, os, calendar, datetime, sys, random, re, colorsys

# ── Windows: declare DPI awareness BEFORE any window is created ───────────────
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

# ─── Smooth-curve helper (used by all graphs) ─────────────────────────────────
def _smooth_curve(xs, ys, n=400, ymin=None, ymax=None):
    import numpy as np
    xs = np.asarray(xs, float); ys = np.asarray(ys, float)
    if len(xs) < 2:
        return xs, ys
    x_fine = np.linspace(xs[0], xs[-1], n)
    try:
        from scipy.interpolate import PchipInterpolator
        y_fine = PchipInterpolator(xs, ys)(x_fine)
    except ImportError:
        y_fine = np.empty_like(x_fine)
        for i in range(len(xs) - 1):
            x0, x1 = xs[i], xs[i+1]; y0, y1 = ys[i], ys[i+1]
            m0 = (ys[i+1]-ys[i-1])/(xs[i+1]-xs[i-1]) if i>0 else (y1-y0)/(x1-x0)
            m1 = (ys[i+2]-ys[i])/(xs[i+2]-xs[i]) if i<len(xs)-2 else (y1-y0)/(x1-x0)
            dx = x1-x0
            mask = (x_fine>=x0) & (x_fine<=x1)
            t = (x_fine[mask]-x0)/dx
            h00=2*t**3-3*t**2+1; h10=t**3-2*t**2+t
            h01=-2*t**3+3*t**2;  h11=t**3-t**2
            y_fine[mask] = h00*y0+h10*dx*m0+h01*y1+h11*dx*m1
    if ymin is not None and ymax is not None:
        y_fine = np.clip(y_fine, ymin, ymax)
    return x_fine, y_fine

# ─── Persistence ──────────────────────────────────────────────────────────────
DATA_FILE   = os.path.join(os.path.dirname(os.path.abspath(__file__)), "habit_data.json")
QUOTES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Hard Quotes.txt")

def load_quotes() -> list:
    """Load non-empty quotes from Hard Quotes.txt, stripping optional 'N. ' prefixes."""
    if not os.path.exists(QUOTES_FILE):
        return []
    quotes = []
    with open(QUOTES_FILE, "r", encoding="utf-8") as f:
        for line in f:
            cleaned = re.sub(r"^\s*\d+\.\s*", "", line).strip()
            if cleaned:
                quotes.append(cleaned)
    return quotes

def _random_visible_color() -> str:
    """Return a random vibrant hex color guaranteed visible on a dark background."""
    for _ in range(30):
        h = random.random()
        s = random.uniform(0.45, 0.88)
        v = random.uniform(0.88, 1.0)
        r, g, b = (int(c * 255) for c in colorsys.hsv_to_rgb(h, s, v))
        # Ensure high perceived luminance against #0A0A14
        if 0.299 * r + 0.587 * g + 0.114 * b >= 150:
            return f"#{r:02X}{g:02X}{b:02X}"
    return "#F1F5F9"

def load_data() -> dict:
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        # migrate: ensure bad-habits keys exist
        d.setdefault("bad_habits",  DEFAULT_BAD_HABITS[:])
        d.setdefault("bad_records", {})
        d.setdefault("notes", {})
        d.setdefault("habit_weights", {})
        d.setdefault("bad_habit_weights", {})
        d.setdefault("habit_schedule", {})
        d.setdefault("bad_habit_schedule", {})
        return d
    return {
        "habits":              DEFAULT_HABITS[:],
        "records":             {},
        "goal":                "Being Productive",
        "moods":               {},
        "bad_habits":          DEFAULT_BAD_HABITS[:],
        "bad_records":         {},
        "notes":               {},
        "habit_weights":       {},
        "bad_habit_weights":   {},
        "habit_schedule":      {},
        "bad_habit_schedule":  {},
    }

def save_data(data: dict):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def month_key(y, m): return f"{y}-{m:02d}"

def _is_separator(name: str) -> bool:
    """Return True if a habit entry is a 'YELLO' horizontal section divider."""
    return name.strip().upper() == "YELLO"

# ─── Defaults ─────────────────────────────────────────────────────────────────
DEFAULT_HABITS = [
    "Wake up before 7am", "Exercise / Meditate", "Check DMs / Email",
    "Study (2hrs+)", "Drink H₂O (2.3L)", "Do Work",
    "No Sugar / Junk food", "Everything Groomed",
    "Read book / Editorial", "Feel Gratitude", "Plan Next Day",
    "Learn New Things", "Sleep before 12am",
]

DEFAULT_BAD_HABITS = [
    "Junk Food", "Social Media > 2hrs", "Skipped Workout",
    "Slept Late (12am+)", "Wasted Time", "Overspending",
]

MOOD_LEVELS = ["Awesome 🤩", "Good 😊", "Normal 😐", "Stressed 😤", "Tired/F**ked 😵"]
MOOD_COLORS = ["#4CAF50",   "#8BC34A", "#FFC107",   "#FF9800",    "#F44336"]
MOOD_SCORES = [4, 3, 2, 1, 0]

# ─── Palette ──────────────────────────────────────────────────────────────────
BG_DARK    = "#0F0F1A"
BG_CARD    = "#1A1A2E"
BG_HEADER  = "#16213E"
ACCENT     = "#7C3AED"
ACCENT2    = "#A78BFA"
FAIL_CLR   = "#EF4444"
WARN_CLR   = "#F59E0B"
GOOD_PILL  = "#16A34A"   # green badge for good total pill performance
TEXT_WHITE = "#F1F5F9"
TEXT_MUTED = "#94A3B8"
GRID_LINE  = "#2D2D44"
ROW_ALT    = "#1E1E32"
ROW_HOVER  = "#252540"
TODAY_TINT = "#1E1245"
IMP_ROW    = "#2E1A1A"   # red-tinted equivalent of BG_CARD (#1A1A2E)
IMP_HOVER  = "#4d2626"   # slightly lighter red for hover on imp rows
NON_DO_FG  = "#F87171"   # light red tint for non-do days horizontal line

FT  = ("Segoe UI", 22, "bold")
FH  = ("Segoe UI", 11, "bold")
FB  = ("Segoe UI", 10)
FS  = ("Segoe UI", 9)
FXS = ("Segoe UI", 7)
FEM = ("Segoe UI", 11)

# ─── Sidebar custom list (allows thin YELLO divider rows) ─────────────────────
class _SidebarHabitList(tk.Frame):
    """Scrollable sidebar list where YELLO separators render as thin 2px bars."""
    def __init__(self, parent, select_bg):
        super().__init__(parent, bg=BG_CARD)
        self.select_bg = select_bg
        self.canvas = tk.Canvas(self, bg=BG_CARD, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=BG_CARD)
        self._cwin = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfig(self._cwin, width=e.width))
        self._rows = []          # [(outer_frame, inner_widget, is_sep, base_bg), ...]
        self._visual_order = []  # current display order of indices
        self._selected = None

    def curselection(self):
        return (self._selected,) if self._selected is not None and 0 <= self._selected < len(self._rows) else ()

    def _apply_row_style(self, idx, selected=False, dragged=False):
        rf, child, is_sep, base_bg = self._rows[idx]
        if is_sep:
            rf.config(bg=BG_CARD)
            child.config(bg="#FACC15" if (selected or dragged) else "#4A4A28")
        else:
            bg = self.select_bg if (selected or dragged) else base_bg
            rf.config(bg=bg)
            child.config(bg=bg, fg="white" if (selected or dragged) else TEXT_WHITE)

    def selection_clear(self, *_):
        if self._selected is not None and 0 <= self._selected < len(self._rows):
            self._apply_row_style(self._selected, selected=False)
        self._selected = None

    def selection_set(self, idx):
        self.selection_clear()
        if 0 <= idx < len(self._rows):
            self._selected = idx
            self._apply_row_style(idx, selected=True)

    def populate(self, items, weights, on_press, on_motion, on_release, on_rclick):
        for w in self.inner.winfo_children():
            w.destroy()
        self._rows = []
        self._selected = None
        for idx, x in enumerate(items):
            is_sep = _is_separator(x)
            if is_sep:
                rf = tk.Frame(self.inner, bg=BG_CARD, pady=2, cursor="hand2")
                rf.pack(fill="x")
                line = tk.Frame(rf, bg="#4A4A28", height=2, cursor="hand2")
                line.pack(fill="x", padx=6)
                self._rows.append((rf, line, True, BG_CARD))
                widgets = (rf, line)
            else:
                is_imp = weights.get(x, "norm") == "imp"
                base_bg = IMP_ROW if is_imp else BG_CARD
                rf = tk.Frame(self.inner, bg=base_bg, cursor="hand2")
                rf.pack(fill="x")
                lbl = tk.Label(rf, text=f"  {x}", font=FS, bg=base_bg,
                               fg=TEXT_WHITE, anchor="w", pady=2, cursor="hand2")
                lbl.pack(fill="x")
                self._rows.append((rf, lbl, False, base_bg))
                widgets = (rf, lbl)
            for w in widgets:
                w.bind("<Button-1>",        lambda e, i=idx: on_press(i, e))
                w.bind("<B1-Motion>",       on_motion)
                w.bind("<ButtonRelease-1>", on_release)
                w.bind("<Button-3>",        lambda e, i=idx: on_rclick(i, e))
        self._visual_order = list(range(len(self._rows)))

    def index_at_y_root(self, y_root):
        if not self._visual_order:
            return -1
        best_pos = 0
        best_dist = float("inf")
        for pos, orig_idx in enumerate(self._visual_order):
            rf = self._rows[orig_idx][0]
            cy = rf.winfo_rooty() + rf.winfo_height() / 2.0
            d = abs(y_root - cy)
            if d < best_dist:
                best_dist = d
                best_pos = pos
        return best_pos

    def preview_move(self, from_idx, to_pos):
        order = list(range(len(self._rows)))
        item = order.pop(from_idx)
        order.insert(to_pos, item)
        self._visual_order = order
        for idx in order:
            self._rows[idx][0].pack_forget()
        for idx in order:
            self._rows[idx][0].pack(fill="x")
            self._apply_row_style(idx, dragged=(idx == from_idx))

    def restore_order(self):
        self._visual_order = list(range(len(self._rows)))
        for rf, *_ in self._rows:
            rf.pack_forget()
        for idx, (rf, *_) in enumerate(self._rows):
            rf.pack(fill="x")
            self._apply_row_style(idx, selected=(idx == self._selected))

# ─── Main window ──────────────────────────────────────────────────────────────
class HabitTrackerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.data = load_data()
        self.today = datetime.date.today()
        self.cur_year  = self.today.year
        self.cur_month = self.today.month
        self.active_tab = "good"   # "good" | "bad" | "notes"
        self.allow_edit_past = False  # OFF by default; allows editing past tasks/mood when ON

        self.overrideredirect(True)
        self.state("zoomed")
        self.configure(bg=BG_DARK)

        self._drag_win_x = 0
        self._drag_win_y = 0
        self._quote_splash = None
        self._main_ui_inited = False
        self._xbtn_held = {0x05: False, 0x06: False}

        quotes = load_quotes()
        if quotes:
            # Keep root invisible while quote splash fades in smoothly from desktop
            try:
                self.attributes("-alpha", 0.0)
            except tk.TclError:
                pass
            self._show_quote_splash(quotes)
        else:
            self._init_main_ui()
        self._schedule_midnight_refresh()

    def _init_main_ui(self):
        if self._main_ui_inited:
            return
        self._main_ui_inited = True
        self._build_chrome()
        self.bind_all("<Alt-Left>",  self._nav_back)
        self.bind_all("<Alt-Right>", self._nav_forward)
        self._poll_mouse_xbuttons()
        self.after(30, self.refresh_grid)
        self.after(80, self._fix_taskbar)

    def _reveal_main_behind_splash(self):
        """Make root opaque and build main UI silently underneath the opaque splash."""
        self._init_main_ui()
        try:
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        if self._quote_splash and self._quote_splash.winfo_exists():
            self._quote_splash.lift()
            self._quote_splash.focus_force()

    def _show_quote_splash(self, quotes) -> bool:
        """Show a full-screen random-color quote overlay with smooth fade-in and double-click fade-out."""
        quote = random.choice(quotes)
        fg_color = _random_visible_color()
        splash_bg = "#0A0A14"

        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()

        splash = tk.Toplevel(self)
        splash.overrideredirect(True)
        splash.configure(bg=splash_bg)
        splash.geometry(f"{sw}x{sh}+0+0")
        splash.transient(self)
        try:
            splash.attributes("-alpha", 0.0)
        except tk.TclError:
            pass

        center = tk.Frame(splash, bg=splash_bg)
        center.place(relx=0.5, rely=0.48, anchor="center")

        q_lbl = tk.Label(
            center,
            text=f'"{quote}"',
            font=("Segoe UI", 26, "bold"),
            fg=fg_color,
            bg=splash_bg,
            wraplength=max(500, int(sw * 0.68)),
            justify="center",
        )
        q_lbl.pack(padx=40, pady=20)

        hint_lbl = tk.Label(
            splash,
            text="double-click anywhere to continue",
            font=("Segoe UI", 10),
            fg="#475569",
            bg=splash_bg,
        )
        hint_lbl.place(relx=0.5, rely=0.92, anchor="center")

        splash._fading_out = False
        dismiss = lambda e=None: self._fade_quote_splash(splash)
        for w in (splash, center, q_lbl, hint_lbl):
            w.bind("<Double-Button-1>", dismiss)

        splash.update_idletasks()
        splash.lift()
        splash.focus_force()
        self._quote_splash = splash
        self._fade_in_quote_splash(splash, step=1, total_steps=20)
        return True

    def _fade_in_quote_splash(self, splash, step=1, total_steps=20):
        """Smooth ~320ms fade-in of the quote splash screen."""
        if not splash.winfo_exists() or getattr(splash, "_fading_out", False):
            return
        t = step / float(total_steps)
        # Ease-out curve so it opens promptly and settles smoothly
        alpha = min(1.0, 1.0 - (1.0 - t) ** 1.6)
        try:
            splash.attributes("-alpha", alpha)
        except tk.TclError:
            self._reveal_main_behind_splash()
            return
        if step >= total_steps:
            self._reveal_main_behind_splash()
            return
        self.after(16, lambda: self._fade_in_quote_splash(splash, step + 1, total_steps))

    def _fade_quote_splash(self, splash, step=None, total_steps=25):
        """Smooth ~400ms fade-out of the quote splash screen."""
        if not splash.winfo_exists():
            return
        if step is None:
            if getattr(splash, "_fading_out", False):
                return
            splash._fading_out = True
            self._reveal_main_behind_splash()
            try:
                cur_alpha = float(splash.attributes("-alpha"))
            except tk.TclError:
                cur_alpha = 1.0
            step = max(1, round((cur_alpha ** (1.0 / 1.25)) * total_steps))

        if step <= 0:
            self._quote_splash = None
            splash.destroy()
            self.focus_force()
            return
        t = step / float(total_steps)
        alpha = t ** 1.25
        try:
            splash.attributes("-alpha", alpha)
        except tk.TclError:
            self._quote_splash = None
            splash.destroy()
            return
        self.after(16, lambda: self._fade_quote_splash(splash, step - 1, total_steps))

    # ── Midnight refresh ───────────────────────────────────────────────────────
    def _schedule_midnight_refresh(self):
        now = datetime.datetime.now()
        tomorrow = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=2, microsecond=0)
        self.after(int((tomorrow - now).total_seconds() * 1000), self._midnight_tick)

    def _midnight_tick(self):
        self.today = datetime.date.today()
        self.refresh_grid()
        self._schedule_midnight_refresh()

    # ═══════════════════════════════════════════════════════════════════════════
    # Chrome
    # ═══════════════════════════════════════════════════════════════════════════
    def _build_chrome(self):
        top = tk.Frame(self, bg=BG_HEADER, pady=10)
        top.pack(fill="x")
        top.bind("<Button-1>",  self._win_drag_start)
        top.bind("<B1-Motion>", self._win_drag_move)

        # Window controls (right, first so they anchor right: order left-to-right: — , ⛶ , ✕)
        ctrl = tk.Frame(top, bg=BG_HEADER)
        ctrl.pack(side="right", padx=8)
        tk.Button(ctrl, text=" ✕ ", command=self._on_close,
                  font=("Segoe UI", 11), bg=BG_HEADER, fg="#FF5F57",
                  activebackground="#FF5F57", activeforeground="white",
                  relief="flat", cursor="hand2").pack(side="right", padx=2)
        tk.Button(ctrl, text=" ⛶ ", command=self._win_toggle_max,
                  font=("Segoe UI", 11), bg=BG_HEADER, fg=TEXT_MUTED,
                  activebackground=BG_CARD, activeforeground="white",
                  relief="flat", cursor="hand2").pack(side="right", padx=2)
        tk.Button(ctrl, text=" — ", command=self._win_minimise,
                  font=("Segoe UI", 11), bg=BG_HEADER, fg=TEXT_MUTED,
                  activebackground=BG_CARD, activeforeground="white",
                  relief="flat", cursor="hand2").pack(side="right", padx=2)

        # Month nav (right)
        nav = tk.Frame(top, bg=BG_HEADER)
        nav.pack(side="right", padx=(6, 18))
        tk.Button(nav, text="◀", command=self._prev_month, font=FH,
                  bg=BG_CARD, fg=ACCENT2, relief="flat", padx=10, pady=4,
                  activebackground=ACCENT, activeforeground="white", cursor="hand2").pack(side="left")
        self.month_label = tk.Label(nav, font=FH, bg=BG_HEADER, fg=TEXT_WHITE, width=14)
        self.month_label.pack(side="left", padx=8)
        tk.Button(nav, text="▶", command=self._next_month, font=FH,
                  bg=BG_CARD, fg=ACCENT2, relief="flat", padx=10, pady=4,
                  activebackground=ACCENT, activeforeground="white", cursor="hand2").pack(side="left")
        tk.Button(nav, text="Today", command=self._goto_today, font=FS,
                  bg=ACCENT, fg="white", relief="flat", padx=8, pady=4,
                  activebackground=ACCENT2, cursor="hand2").pack(side="left", padx=(12, 0))

        # Live 12h AM/PM clock placed cleanly to the left of month nav
        self.clock_label = tk.Label(
            top, text="", font=("Segoe UI", 10, "bold"),
            bg=BG_CARD, fg=ACCENT2, padx=12, pady=5
        )
        self.clock_label.pack(side="right", padx=(12, 14))
        self._tick_clock()

        # Title (left)
        tk.Label(top, text="✨", font=("Segoe UI", 20), bg=BG_HEADER, fg=ACCENT2).pack(side="left", padx=(18, 4))
        tk.Label(top, text="Being a Better Version of Me", font=FT,
                 bg=BG_HEADER, fg=TEXT_WHITE).pack(side="left")

        # ── Tab buttons ───────────────────────────────────────────────────────
        tab_bar = tk.Frame(top, bg=BG_HEADER)
        tab_bar.pack(side="left", padx=20)

        self._tab_btns = {}
        tabs = [("good", "🌟  Good Habits"), ("bad", "⚠️  Bad Habits"), ("notes", "📝  Notes")]
        for tab_id, label in tabs:
            btn = tk.Button(
                tab_bar, text=label, font=FS,
                relief="flat", padx=12, pady=6, cursor="hand2",
                command=lambda t=tab_id: self._switch_tab(t),
            )
            btn.pack(side="left", padx=3)
            self._tab_btns[tab_id] = btn
        self._update_tab_styles()

        # Body
        body = tk.Frame(self, bg=BG_DARK)
        body.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(body, bg=BG_CARD, width=180)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._build_sidebar(self.sidebar)

        right = tk.Frame(body, bg=BG_DARK)
        right.pack(side="left", fill="both", expand=True)
        self._build_scroll_area(right)

    def _switch_tab(self, tab_id):
        if self.active_tab == tab_id:
            return
        if self.active_tab == "notes" and hasattr(self, "_note_editor") and self._note_editor.winfo_exists():
            try: self._autosave_note()
            except Exception: pass
        self.active_tab = tab_id
        self._update_tab_styles()
        # Rebuild sidebar for new tab
        for w in self.sidebar.winfo_children():
            w.destroy()
        if tab_id == "notes":
            self._build_notes_sidebar(self.sidebar)
            self._show_notes()
        else:
            self._build_sidebar(self.sidebar)
            self.refresh_grid()

    def _can_navigate_pages(self) -> bool:
        if self._quote_splash and self._quote_splash.winfo_exists():
            return False
        if self.grab_current() not in (None, self):
            return False
        return True

    def _step_tab(self, delta: int):
        """Circularly step through good -> bad -> notes -> good."""
        if not self._can_navigate_pages():
            return
        order = ("good", "bad", "notes")
        idx = order.index(self.active_tab) if self.active_tab in order else 0
        self._switch_tab(order[(idx + delta) % len(order)])

    def _nav_back(self, event=None):
        """Move backward circularly across tabs (Alt+Left / Mouse Back)."""
        self._step_tab(-1)
        return "break"

    def _nav_forward(self, event=None):
        """Move forward circularly across tabs (Alt+Right / Mouse Forward)."""
        self._step_tab(1)
        return "break"

    def _poll_mouse_xbuttons(self):
        """Poll Windows VK_XBUTTON1 / VK_XBUTTON2 (gaming mouse Back/Forward) cleanly on UI loop."""
        if sys.platform != "win32":
            return
        try:
            import ctypes, ctypes.wintypes as wt
            user32 = ctypes.windll.user32
            fg = user32.GetForegroundWindow()
            fg_pid = wt.DWORD(0)
            if fg:
                user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
            active = (fg_pid.value == os.getpid())
            for vk, fn in ((0x05, self._nav_back), (0x06, self._nav_forward)):
                st = user32.GetAsyncKeyState(vk)
                is_down = bool(st & 0x8000)
                tapped  = bool(st & 0x0001)
                if active and not self._xbtn_held[vk] and (is_down or tapped):
                    self._xbtn_held[vk] = True
                    fn()
                elif not is_down:
                    self._xbtn_held[vk] = False
        except Exception:
            pass
        if self.winfo_exists():
            self.after(25, self._poll_mouse_xbuttons)

    def _update_tab_styles(self):
        note_color = "#F59E0B"  # amber for notes tab
        for tab_id, btn in self._tab_btns.items():
            if tab_id == self.active_tab:
                if tab_id == "notes":
                    btn.config(bg=note_color, fg="white", activebackground="#D97706", activeforeground="white")
                elif tab_id == "bad":
                    btn.config(bg=FAIL_CLR, fg="white", activebackground="#DC2626", activeforeground="white")
                else:
                    btn.config(bg=ACCENT, fg="white", activebackground=ACCENT2, activeforeground="white")
            else:
                btn.config(bg=BG_CARD, fg=TEXT_MUTED, activebackground=BG_HEADER, activeforeground=TEXT_WHITE)

    def _tick_clock(self):
        """Update the top bar 12-hour AM/PM clock every second."""
        if hasattr(self, "clock_label") and self.clock_label.winfo_exists():
            now_str = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
            self.clock_label.config(text=f"🕒  {now_str}")
            self.after(1000, self._tick_clock)

    # ── Custom window controls ─────────────────────────────────────────────────
    def _win_drag_start(self, e): self._drag_win_x=e.x_root-self.winfo_x(); self._drag_win_y=e.y_root-self.winfo_y()
    def _win_drag_move(self, e):
        if self.state() != "zoomed":
            self.geometry(f"+{e.x_root-self._drag_win_x}+{e.y_root-self._drag_win_y}")

    def _fix_taskbar(self):
        if sys.platform != "win32": return
        try:
            import ctypes
            GWL_EXSTYLE=-20; WS_EX_APPWINDOW=0x00040000; WS_EX_TOOLWINDOW=0x00000080
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW)
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
            if self._quote_splash and self._quote_splash.winfo_exists():
                self._quote_splash.lift()
                self._quote_splash.focus_force()
        except Exception: pass

    def _win_minimise(self):
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
                return
            except Exception: pass
        self.iconify()

    def _win_toggle_max(self):
        if self.state() == "zoomed": self.state("normal"); self.geometry("1360x860")
        else: self.state("zoomed")

    # ── Sidebar ────────────────────────────────────────────────────────────────
    def _build_sidebar(self, parent):
        is_bad = (self.active_tab == "bad")
        label  = "BAD HABITS" if is_bad else "HABITS"
        tk.Label(parent, text=label, font=FH, bg=BG_CARD,
                 fg=FAIL_CLR if is_bad else ACCENT2, pady=10).pack(fill="x", padx=10)

        self._drag_idx = self._drag_ghost = self._drag_target = None

        lf = tk.Frame(parent, bg=BG_CARD)
        lf.pack(fill="both", expand=True, padx=6)
        self.habit_listbox = _SidebarHabitList(lf, FAIL_CLR if is_bad else ACCENT)
        self.habit_listbox.pack(fill="both", expand=True)

        tk.Label(parent, text="⠿ drag to reorder", font=("Segoe UI", 7),
                 bg=BG_CARD, fg=GRID_LINE).pack(pady=(0, 1))

        bf = tk.Frame(parent, bg=BG_CARD, pady=4)
        bf.pack(fill="x", padx=6)
        add_cmd    = self._add_bad_habit    if is_bad else self._add_habit
        rename_cmd = self._rename_bad_habit if is_bad else self._rename_habit
        remove_cmd = self._remove_bad_habit if is_bad else self._remove_habit
        for txt, cmd in [("+ Add", add_cmd), ("✎ Rename", rename_cmd), ("✕ Remove", remove_cmd)]:
            tk.Button(bf, text=txt, command=cmd, font=FS,
                      bg=BG_DARK, fg=TEXT_WHITE, relief="flat", pady=4,
                      activebackground=FAIL_CLR if is_bad else ACCENT,
                      activeforeground="white", cursor="hand2").pack(fill="x", pady=1)

        tk.Label(parent, text="THIS MONTH", font=FS, bg=BG_CARD, fg=TEXT_MUTED).pack(pady=(6, 2))
        self.stats_label = tk.Label(parent, text="", font=FS, bg=BG_CARD,
                                    fg=FAIL_CLR if is_bad else ACCENT2, justify="left")
        self.stats_label.pack(padx=10, fill="x")

        # Bottom controls: Past lock + Readme button
        bottom_box = tk.Frame(parent, bg=BG_CARD)
        bottom_box.pack(side="bottom", fill="x", padx=8, pady=(2, 8))

        self.sidebar_lock_lbl = tk.Label(
            bottom_box,
            text="🔓 Past: Editable" if self.allow_edit_past else "🔒 Past: Locked",
            font=("Segoe UI", 8, "bold"),
            bg=BG_CARD,
            fg="#10B981" if self.allow_edit_past else TEXT_MUTED,
            cursor="hand2"
        )
        self.sidebar_lock_lbl.pack(pady=(0, 5))
        self.sidebar_lock_lbl.bind("<Button-1>", lambda e: self._toggle_allow_edit_past())

        tk.Button(
            bottom_box, text="📖  Readme", command=self._show_readme,
            font=("Segoe UI", 8, "bold"), bg=BG_DARK, fg=ACCENT2,
            relief="flat", pady=4,
            activebackground=FAIL_CLR if is_bad else ACCENT,
            activeforeground="white", cursor="hand2"
        ).pack(fill="x", padx=8)

    # ── Drag-and-drop ──────────────────────────────────────────────────────────
    def _habits_list(self):
        return self.data["bad_habits"] if self.active_tab == "bad" else self.data["habits"]

    def _populate_habit_listbox(self, items, is_bad):
        """Render habit list items in the sidebar, styling YELLO dividers and Important tasks."""
        wt_store = "bad_habit_weights" if is_bad else "habit_weights"
        self.habit_listbox.populate(
            items,
            self.data[wt_store],
            on_press=self._drag_start,
            on_motion=self._drag_motion,
            on_release=self._drag_drop,
            on_rclick=lambda idx, e, is_b=is_bad: self._listbox_toggle_imp(idx, e, is_b),
        )

    def _drag_start(self, idx, event):
        lb = self.habit_listbox
        h  = self._habits_list()
        if idx < 0 or idx >= len(h): return
        self._drag_idx = idx; self._drag_target = idx
        lb.selection_set(idx)
        ghost = tk.Toplevel(self)
        ghost.overrideredirect(True); ghost.attributes("-alpha", 0.80); ghost.attributes("-topmost", True)
        is_sep = _is_separator(h[idx])
        tk.Label(
            ghost,
            text="  ━━ YELLO ━━  " if is_sep else f"  {h[idx]}  ",
            font=FS,
            bg="#854D0E" if is_sep else ACCENT,
            fg="#FACC15" if is_sep else "white",
            relief="flat", padx=4, pady=4,
        ).pack()
        self._drag_ghost = ghost; self._move_ghost(event)

    def _drag_motion(self, event):
        if self._drag_idx is None: return
        self._move_ghost(event)
        lb = self.habit_listbox; h = self._habits_list()
        target = max(0, min(lb.index_at_y_root(event.y_root), len(h) - 1))
        if target != self._drag_target:
            self._drag_target = target
            lb.preview_move(self._drag_idx, target)

    def _drag_drop(self, event):
        if self._drag_idx is None: return
        if self._drag_ghost: self._drag_ghost.destroy(); self._drag_ghost = None
        h = self._habits_list()
        target = self._drag_target if self._drag_target is not None else self._drag_idx
        if target != self._drag_idx:
            item = h.pop(self._drag_idx); h.insert(target, item)
            save_data(self.data); self.refresh_grid()
        else:
            self.habit_listbox.restore_order()
        self._drag_idx = self._drag_target = None

    def _move_ghost(self, event):
        if self._drag_ghost:
            self._drag_ghost.geometry(f"+{event.x_root+12}+{event.y_root-10}")

    def _on_global_mousewheel(self, event):
        """Scroll sidebar habit list when hovered over it, otherwise scroll main grid."""
        # Do not scroll background window when a modal dialog / Toplevel is active or hovered
        if event.widget.winfo_toplevel() is not self or self.grab_current() not in (None, self):
            return
        lb = getattr(self, "habit_listbox", None)
        if self.active_tab != "notes" and lb is not None and lb.winfo_exists():
            lx, ly = lb.winfo_rootx(), lb.winfo_rooty()
            lw, lh = lb.winfo_width(), lb.winfo_height()
            if lx <= event.x_root <= lx + lw and ly <= event.y_root <= ly + lh:
                if lb.inner.winfo_height() > lb.canvas.winfo_height():
                    lb.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
                return
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    # ── Scroll area ────────────────────────────────────────────────────────────
    def _build_scroll_area(self, parent):
        self.canvas = tk.Canvas(parent, bg=BG_DARK, highlightthickness=0)
        v_sb = tk.Scrollbar(parent, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=v_sb.set)
        v_sb.pack(side="right", fill="y")
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=BG_DARK)
        self._cwin  = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.canvas.bind_all("<MouseWheel>", self._on_global_mousewheel)

    def _on_canvas_resize(self, event): self._update_canvas_width(event.width)

    def _update_canvas_width(self, canvas_w=None):
        SIDEBAR_W   = 195
        dim         = calendar.monthrange(self.cur_year, self.cur_month)[1]
        content_min = 220 + dim * 32 + 70
        screen_based = self.winfo_screenwidth() - SIDEBAR_W
        self.canvas.itemconfig(self._cwin, width=max(screen_based, content_min, canvas_w or 0))

    # ═══════════════════════════════════════════════════════════════════════════
    # Grid rebuild
    # ═══════════════════════════════════════════════════════════════════════════
    def refresh_grid(self):
        # Notes tab has its own renderer
        if self.active_tab == "notes":
            self._show_notes()
            return

        for w in self.inner.winfo_children():
            w.destroy()
        self.today = datetime.date.today()
        self._update_canvas_width()

        y, m = self.cur_year, self.cur_month
        self.month_label.config(text=datetime.date(y, m, 1).strftime("%B  %Y"))
        dim = calendar.monthrange(y, m)[1]
        mk  = month_key(y, m)

        is_bad  = (self.active_tab == "bad")
        habits  = self.data["bad_habits"]  if is_bad else self.data["habits"]
        records = self.data["bad_records"].get(mk, {}) if is_bad else self.data["records"].get(mk, {})
        moods   = self.data["moods"].get(mk, {})

        # sidebar list
        self._populate_habit_listbox(habits, is_bad)

        G = tk.Frame(self.inner, bg=BG_DARK)
        G.pack(fill="x", padx=4, pady=4)
        self._grid_frame = G
        G.columnconfigure(0, minsize=220, weight=0)
        for d in range(1, dim + 1):
            G.columnconfigure(d, minsize=32, weight=1, uniform="days")
        G.columnconfigure(dim + 1, minsize=58, weight=0)

        crow = 0

        def section_banner(text, grid_row, color=ACCENT):
            fr = tk.Frame(G, bg=BG_HEADER)
            fr.grid(row=grid_row, column=0, columnspan=dim+2, sticky="ew", pady=(8, 0))
            tk.Label(fr, text=text, font=("Segoe UI", 9, "bold"),
                     bg=BG_HEADER, fg=color, padx=10, pady=5).pack(side="left")
            return grid_row + 1

        def divider(grid_row, color=ACCENT, h=2):
            tk.Frame(G, bg=color, height=h).grid(
                row=grid_row, column=0, columnspan=dim+2, sticky="ew")
            return grid_row + 1

        today_d = self.today.day if y==self.today.year and m==self.today.month else -1

        def day_bg(base, d): return TODAY_TINT if d == today_d else base

        def is_day_editable(d):
            if y == self.today.year and m == self.today.month and d == today_d:
                return True
            if self.allow_edit_past:
                if y < self.today.year: return True
                if y == self.today.year and m < self.today.month: return True
                if y == self.today.year and m == self.today.month and d < self.today.day: return True
            return False

        # ── Date header ───────────────────────────────────────────────────────
        hdr_title = "BAD HABITS / TO AVOID" if is_bad else "HABIT / ROUTINE"
        tk.Label(G, text=hdr_title, font=FH, bg=BG_HEADER,
                 fg=FAIL_CLR if is_bad else ACCENT2, anchor="w", padx=8).grid(
            row=crow, column=0, sticky="ew", ipady=6)

        for d in range(1, dim+1):
            dt = datetime.date(y, m, d)
            is_today = (d == today_d); is_we = dt.weekday() >= 5
            bg = ACCENT if is_today else day_bg(BG_HEADER, d)
            fg = "white" if is_today else (NON_DO_FG if is_we else TEXT_MUTED)
            tk.Label(G, text=str(d),
                     font=("Segoe UI", 9, "bold") if is_today else FS,
                     bg=bg, fg=fg, anchor="center").grid(
                row=crow, column=d, sticky="ew", padx=1, ipady=4)

        tk.Label(G, text="TOTAL", font=FH, bg=BG_HEADER, fg=ACCENT2, anchor="center").grid(
            row=crow, column=dim+1, sticky="ew", padx=(4,2), ipady=6)
        crow += 1

        # day-letter row
        tk.Label(G, text="", bg=BG_HEADER).grid(row=crow, column=0, sticky="ew")
        for d in range(1, dim+1):
            dt = datetime.date(y, m, d)
            fg = NON_DO_FG if dt.weekday()>=5 else TEXT_MUTED
            tk.Label(G, text=dt.strftime("%a")[0], font=FXS,
                     bg=day_bg(BG_HEADER, d), fg=fg, anchor="center").grid(
                row=crow, column=d, sticky="ew", padx=1, pady=(0,3))
        tk.Label(G, text="", bg=BG_HEADER).grid(row=crow, column=dim+1, sticky="ew")
        crow += 1

        crow = divider(crow, FAIL_CLR if is_bad else ACCENT)
        banner_color = FAIL_CLR if is_bad else ACCENT
        crow = section_banner("BAD HABITS (mark when done)" if is_bad else "HABIT ROUTINE", crow, banner_color)

        # ── Habit rows ────────────────────────────────────────────────────────
        self.check_vars   = {}
        self._pill_labels = {}
        self._imp_row_bgs = {}   # habit → base row_bg (for hover restore)
        chk_accent = FAIL_CLR if is_bad else ACCENT
        wt_store  = "bad_habit_weights" if is_bad else "habit_weights"
        sc_store  = "bad_habit_schedule" if is_bad else "habit_schedule"

        task_num = 0
        for i, habit in enumerate(habits):
            if _is_separator(habit):
                tk.Frame(G, bg="#4A4A28", height=2).grid(
                    row=crow, column=0, columnspan=dim+2, sticky="ew", pady=0
                )
                crow += 1
                continue
            task_num += 1
            is_imp  = self.data[wt_store].get(habit, "norm") == "imp"
            row_bg  = IMP_ROW if is_imp else BG_CARD
            self._imp_row_bgs[habit] = row_bg
            sched_days = self._sched_days(habit, is_bad, y, m, dim)
            total  = 0
            lbl = tk.Label(G, text=f"{task_num}. {habit}", font=FB,
                           bg=row_bg, fg=TEXT_WHITE,
                           anchor="w", padx=8)
            lbl.grid(row=crow, column=0, sticky="ew", ipady=5)
            hover_bg = IMP_HOVER if is_imp else ROW_HOVER
            lbl.bind("<Enter>", lambda e, r=crow, hb=hover_bg: self._row_hover(G, r, dim, hb))
            lbl.bind("<Leave>", lambda e, r=crow, c=row_bg: self._row_hover(G, r, dim, c))
            lbl.bind("<Button-3>", lambda e, h=habit, is_b=is_bad: self._show_habit_menu(e, h, is_b))
            lbl.config(cursor="hand2")

            for d in range(1, dim+1):
                is_sched = d in sched_days
                checked  = records.get(habit, {}).get(str(d), False) if is_sched else False
                if checked: total += 1
                var = tk.BooleanVar(value=checked)
                self.check_vars[(habit, d)] = var
                if not is_sched:
                    cell_bg = row_bg
                    cell_txt, cell_font, cell_fg = "—", ("Segoe UI", 12), NON_DO_FG
                    cell_cursor = "arrow"
                elif checked:
                    cell_bg, cell_txt = chk_accent, "✓"
                    cell_font, cell_fg, cell_cursor = ("Segoe UI", 10, "bold"), "white", "hand2"
                elif d == today_d:
                    cell_bg, cell_txt = TODAY_TINT, "·"
                    cell_font, cell_fg, cell_cursor = ("Segoe UI", 12), ACCENT2, "hand2"
                else:
                    cell_bg, cell_txt = row_bg, "·"
                    cell_font, cell_fg, cell_cursor = ("Segoe UI", 12), GRID_LINE, "hand2" if is_day_editable(d) else "arrow"
                cell = tk.Label(G, text=cell_txt, font=cell_font, bg=cell_bg,
                                fg=cell_fg, anchor="center", cursor=cell_cursor)
                cell.grid(row=crow, column=d, sticky="ew", padx=1, pady=2)
                if is_sched:
                    cell.bind("<Button-1>",
                              lambda e, h=habit, day=d, v=var, c=cell, rb=row_bg:
                              self._toggle_cell(h, day, v, c, rb, dim, chk_accent))
                # All cells trigger row highlight (dead cells stay dark via SKIP set)
                cell.bind("<Enter>", lambda e, r=crow, hb=hover_bg: self._row_hover(G, r, dim, hb))
                cell.bind("<Leave>", lambda e, r=crow, c=row_bg: self._row_hover(G, r, dim, c))

            pill_txt, pill_bg = self._pill_style(habit, total, len(sched_days), is_bad)
            pill = tk.Label(G, text=pill_txt, font=("Segoe UI", 10, "bold"),
                            bg=pill_bg, fg="white", anchor="center")
            pill._is_pill = True
            pill.grid(row=crow, column=dim+1, sticky="ew", padx=(4,2), pady=2)
            pill.bind("<Enter>", lambda e, r=crow, hb=hover_bg: self._row_hover(G, r, dim, hb))
            pill.bind("<Leave>", lambda e, r=crow, c=row_bg: self._row_hover(G, r, dim, c))
            self._pill_labels[habit] = pill
            crow += 1

        # ── Per-day summary rows (tasks left + % done) ────────────────────────
        n_habits = sum(1 for h in habits if not _is_separator(h))
        self._left_labels = {}
        self._pct_labels  = {}

        day_metrics = [self._day_metrics(d, habits, records, is_bad, y, m, dim) for d in range(1, dim+1)]

        left_label = "Bad acts" if is_bad else "Tasks left"
        tk.Label(G, text=left_label, font=FS, bg=BG_HEADER,
                 fg=TEXT_MUTED, anchor="w", padx=8).grid(
            row=crow, column=0, sticky="ew", ipady=4)
        for d, (_, done_d, left_d, _, _, _) in enumerate(day_metrics, start=1):
            if is_bad:
                val_txt = str(done_d)
                val_fg  = FAIL_CLR if done_d > 0 else TEXT_MUTED
            else:
                val_txt = str(left_d)
                val_fg  = "#4ADE80" if left_d == 0 else (WARN_CLR if left_d <= 2 else FAIL_CLR)
            lbl = tk.Label(G, text=val_txt if n_habits else "—", font=("Segoe UI", 9, "bold"),
                           bg=day_bg(BG_HEADER, d), fg=val_fg, anchor="center")
            lbl.grid(row=crow, column=d, sticky="ew", padx=1, ipady=4)
            self._left_labels[d] = lbl
        tk.Label(G, text="", bg=BG_HEADER).grid(row=crow, column=dim+1, sticky="ew")
        crow += 1

        pct_label = "% slipped" if is_bad else "% done"
        tk.Label(G, text=pct_label, font=FS, bg=BG_HEADER,
                 fg=TEXT_MUTED, anchor="w", padx=8).grid(
            row=crow, column=0, sticky="ew", ipady=4)
        for d, (_, _, _, _, _, pct_d) in enumerate(day_metrics, start=1):
            if is_bad:
                val_fg = FAIL_CLR if pct_d >= 50 else (WARN_CLR if pct_d > 0 else "#4ADE80")
            else:
                val_fg = "#4ADE80" if pct_d >= 70 else (WARN_CLR if pct_d >= 40 else FAIL_CLR)
            lbl = tk.Label(G, text=f"{pct_d}%" if n_habits else "—", font=("Segoe UI", 9, "bold"),
                           bg=day_bg(BG_HEADER, d), fg=val_fg, anchor="center")
            lbl.grid(row=crow, column=d, sticky="ew", padx=1, ipady=4)
            self._pct_labels[d] = lbl
        tk.Label(G, text="", bg=BG_HEADER).grid(row=crow, column=dim+1, sticky="ew")
        crow += 1

        # ── Progress chart ─────────────────────────────────────────────────────
        crow = divider(crow, GRID_LINE, 1)
        day_pct = [m_info[5] for m_info in day_metrics]
        area_frame = tk.Frame(G, bg=BG_CARD)
        area_frame.grid(row=crow, column=0, columnspan=dim+2, sticky="ew", padx=0, pady=(0,6))
        crow += 1
        chart_color = "#FF4444" if is_bad else "#4ADE80"
        chart_title = "Bad Habit Frequency" if is_bad else "Daily progress"
        chart_sub   = "Days you gave in to a bad habit." if is_bad else "Your completed habits as a percentage of your daily goal."
        self._draw_area_chart(area_frame, day_pct, dim, chart_color, chart_title, chart_sub, is_bad)
        self._area_frame = area_frame

        # ── Mood section (Good tab only) ───────────────────────────────────────
        if not is_bad:
            crow = divider(crow, GRID_LINE, 1)
            crow = section_banner("MOOD TRACKER", crow)

            self._mood_dots = {}  # (day, mood_idx) → label widget

            for mi, (mood, mcolor) in enumerate(zip(MOOD_LEVELS, MOOD_COLORS)):
                row_bg = BG_CARD
                mlbl = tk.Label(G, text=mood, font=FB, bg=row_bg,
                         fg=mcolor, anchor="w", padx=8)
                mlbl.grid(row=crow, column=0, sticky="ew", ipady=4)
                mlbl.bind("<Enter>", lambda e, r=crow: self._row_hover(G, r, dim, ROW_HOVER))
                mlbl.bind("<Leave>", lambda e, r=crow, c=row_bg: self._row_hover(G, r, dim, c))
                for d in range(1, dim+1):
                    selected = moods.get(str(d)) == mood
                    dot = tk.Label(G, text="●" if selected else "○", font=FEM,
                                   bg=day_bg(row_bg, d),
                                   fg=mcolor if selected else GRID_LINE,
                                   anchor="center", cursor="hand2" if is_day_editable(d) else "arrow")
                    dot.grid(row=crow, column=d, sticky="ew", padx=1, pady=2)
                    dot.bind("<Button-1>", lambda e, mo=mood, day=d: self._set_mood(mo, day))
                    dot.bind("<Enter>", lambda e, r=crow: self._row_hover(G, r, dim, ROW_HOVER))
                    dot.bind("<Leave>", lambda e, r=crow, c=row_bg: self._row_hover(G, r, dim, c))
                    self._mood_dots[(d, mi)] = dot
                end_lbl = tk.Label(G, text="", bg=row_bg)
                end_lbl.grid(row=crow, column=dim+1, sticky="ew")
                end_lbl.bind("<Enter>", lambda e, r=crow: self._row_hover(G, r, dim, ROW_HOVER))
                end_lbl.bind("<Leave>", lambda e, r=crow, c=row_bg: self._row_hover(G, r, dim, c))
                crow += 1

            # Mood area chart (same style as progress chart)
            crow = divider(crow, GRID_LINE, 1)
            mg_frame = tk.Frame(G, bg=BG_CARD)
            mg_frame.grid(row=crow, column=0, columnspan=dim+2, sticky="ew", padx=0, pady=(0,8))
            crow += 1
            self._draw_mood_chart(mg_frame, moods, dim)
            self._mg_frame = mg_frame
        else:
            self._mg_frame = None

        # ── Bottom Switch: Allow editing previous days' tasks or mood ──────────
        crow = divider(crow, GRID_LINE, 1)
        crow = self._build_past_edit_switch(G, crow, dim, is_bad)

        # Store chart context
        self._chart_dim    = dim
        self._chart_mk     = mk
        self._chart_habits = habits
        self._chart_is_bad = is_bad
        self._chart_color  = chart_color

        self._update_stats(records, habits, dim, is_bad)

    # ═══════════════════════════════════════════════════════════════════════════
    # Charts
    # ═══════════════════════════════════════════════════════════════════════════
    def _chart_margins(self, dim):
        """Return (left_frac, right_frac, total_w) measured directly from the grid day columns."""
        G = getattr(self, "_grid_frame", None)
        if G is not None and G.winfo_exists():
            G.update_idletasks()
            total_w = G.winfo_width()
            if total_w > 10:
                x1, _, w1, _ = G.grid_bbox(1, 0)
                xd, _, wd, _ = G.grid_bbox(dim, 0)
                if wd > 0 and xd + wd > x1:
                    return x1 / total_w, (xd + wd) / total_w, total_w
        SIDEBAR_W = 195
        total_w   = max(self.winfo_screenwidth() - SIDEBAR_W - 8, 1)
        name_w    = 220
        total_col = 58
        return name_w / total_w, 1.0 - total_col / total_w, total_w

    def _mount_aligned_figure(self, parent, dim, height_in):
        """Create a matplotlib (fig, ax) sized and horizontally aligned to grid columns 1..dim."""
        from matplotlib.figure import Figure
        dpi = 90
        left_f, right_f, total_w = self._chart_margins(dim)
        fig = Figure(figsize=(max(6.0, total_w / dpi), height_in), dpi=dpi, facecolor=BG_CARD)
        ax  = fig.add_subplot(111, facecolor=BG_CARD)
        fig.subplots_adjust(left=left_f, right=right_f, top=0.92, bottom=0.14)
        return fig, ax

    def _pack_aligned_canvas(self, parent, fig, dim):
        """Pack matplotlib canvas and keep x-axis aligned to grid columns across resizes."""
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        cv = FigureCanvasTkAgg(fig, master=parent)
        tk_w = cv.get_tk_widget()
        tk_w.configure(bg=BG_CARD, highlightthickness=0, bd=0)
        cv.draw()
        tk_w.pack(fill="x", padx=0, pady=(4, 10))
        def _sync_align(e):
            if e.width > 10 and abs(e.width - getattr(tk_w, "_last_w", 0)) > 1:
                tk_w._last_w = e.width
                lf, rf, _ = self._chart_margins(dim)
                fig.subplots_adjust(left=lf, right=rf)
                cv.draw_idle()
        tk_w.bind("<Configure>", _sync_align)

    def _draw_area_chart(self, parent, day_pct, dim, line_color, title, subtitle, is_bad=False):
        """Filled area chart — green for good habits, red for bad habits."""
        elapsed = self._elapsed_days(self.cur_year, self.cur_month, dim)
        avg = round(sum(day_pct[:elapsed]) / elapsed) if elapsed > 0 and day_pct else 0
        xs  = list(range(1, dim+1))

        hdr = tk.Frame(parent, bg=BG_CARD)
        hdr.pack(fill="x", padx=12, pady=(10, 0))
        tk.Label(hdr, text=title, font=("Segoe UI", 13, "bold"),
                 bg=BG_CARD, fg=TEXT_WHITE).pack(side="left")
        avg_label = f"{avg}% marked" if is_bad else f"{avg}% average"
        tk.Label(hdr, text=avg_label, font=("Segoe UI", 11),
                 bg=BG_CARD, fg=line_color).pack(side="right")
        tk.Label(parent, text=subtitle, font=("Segoe UI", 8),
                 bg=BG_CARD, fg=TEXT_MUTED).pack(anchor="w", padx=14)

        try:
            import matplotlib; matplotlib.use("TkAgg")
            import numpy as np

            fig, ax = self._mount_aligned_figure(parent, dim, 2.8)

            ys = day_pct
            x_fine, y_fine = _smooth_curve(np.array(xs, float), np.array(ys, float),
                                           n=400, ymin=0, ymax=100)
            ax.fill_between(x_fine, y_fine, alpha=0.22, color=line_color, zorder=1)
            ax.plot(x_fine, y_fine, color=line_color, linewidth=2.0, zorder=2)
            ax.scatter(xs, ys, color=line_color, s=30, zorder=3,
                       edgecolors=BG_CARD, linewidths=0.8)

            ax.set_xlim(0.5, dim+0.5)
            ax.set_ylim(-5, 108)
            ax.set_xticks(xs)
            ax.set_xticklabels([str(d) for d in xs], fontsize=6.5, color=TEXT_MUTED)
            ax.set_yticks([0, 25, 50, 75, 100])
            ax.set_yticklabels(["0%","25%","50%","75%","100%"], fontsize=7, color=TEXT_MUTED)
            ax.tick_params(axis="both", length=0)
            for sp in ax.spines.values(): sp.set_visible(False)
            ax.grid(axis="y", color=GRID_LINE, linewidth=0.5, alpha=0.6)
            ax.axhline(100, color=GRID_LINE, linewidth=0.5, linestyle="--", alpha=0.4)

            self._pack_aligned_canvas(parent, fig, dim)

        except ImportError:
            self._fallback_area_canvas(parent, day_pct, dim, line_color)

    def _fallback_area_canvas(self, parent, day_pct, dim, color):
        H = 160
        cv = tk.Canvas(parent, bg=BG_CARD, height=H, highlightthickness=0)
        cv.pack(fill="x", padx=0, pady=(4,10))
        cv.update_idletasks()
        lf, rf, tw = self._chart_margins(dim)
        W = cv.winfo_width() or tw or 900
        PL, PR, PT, PB = lf * W, (1.0 - rf) * W, 10, 24
        def px(d): return PL + (d - 0.5) / max(dim, 1) * (W - PL - PR)
        def py(p): return PT+(1-p/100)*(H-PT-PB)
        for p in [0,25,50,75,100]:
            yy=py(p); cv.create_line(PL,yy,W-PR,yy,fill=GRID_LINE,dash=(3,4))
            cv.create_text(PL-4,yy,text=f"{p}%",anchor="e",fill=TEXT_MUTED,font=FXS)
        if dim>0:
            pts=[]
            for d in range(1,dim+1): pts+=[px(d),py(day_pct[d-1])]
            poly=[px(1),py(0)]+pts+[px(dim),py(0)]
            cv.create_polygon(poly,fill=color,stipple="gray25",outline="",smooth=True)
            if len(pts)>=4: cv.create_line(*pts,fill=color,width=2,smooth=True)
            for d in range(1,dim+1):
                x,y=px(d),py(day_pct[d-1])
                cv.create_oval(x-3,y-3,x+3,y+3,fill=color,outline=BG_CARD,width=1)

    def _draw_mood_chart(self, parent, moods, dim):
        """Mood score as a filled area chart — same visual style as the habit chart."""
        xs, ys, colors = [], [], []
        for d in range(1, dim+1):
            mood = moods.get(str(d))
            if mood and mood in MOOD_LEVELS:
                idx = MOOD_LEVELS.index(mood)
                xs.append(d); ys.append(MOOD_SCORES[idx]); colors.append(MOOD_COLORS[idx])

        hdr = tk.Frame(parent, bg=BG_CARD)
        hdr.pack(fill="x", padx=12, pady=(10,0))
        tk.Label(hdr, text="Mood Graph", font=("Segoe UI", 13, "bold"),
                 bg=BG_CARD, fg=TEXT_WHITE).pack(side="left")
        if xs:
            avg_score = sum(ys)/len(ys)
            avg_lbl = MOOD_LEVELS[min(range(len(MOOD_SCORES)),
                                      key=lambda i: abs(MOOD_SCORES[i]-avg_score))]
            tk.Label(hdr, text=f"avg: {avg_lbl.split()[0]}", font=("Segoe UI",11),
                     bg=BG_CARD, fg=ACCENT2).pack(side="right")
        tk.Label(parent, text="Your mood score per day (4=Awesome → 0=Tired/F**ked).",
                 font=("Segoe UI", 8), bg=BG_CARD, fg=TEXT_MUTED).pack(anchor="w", padx=14)

        try:
            import matplotlib; matplotlib.use("TkAgg")
            import numpy as np

            fig, ax = self._mount_aligned_figure(parent, dim, 2.5)

            if len(xs) >= 2:
                x_fine, y_fine = _smooth_curve(np.array(xs, float), np.array(ys, float),
                                               n=400, ymin=0, ymax=5)
                ax.fill_between(x_fine, y_fine, alpha=0.18, color=ACCENT2, zorder=1)
                ax.plot(x_fine, y_fine, color=ACCENT2, linewidth=2.2, zorder=2)
            if xs:
                ax.scatter(xs, ys, c=colors, s=60, zorder=3, edgecolors=BG_CARD, linewidths=1)

            # draw all days on x-axis so it aligns with the grid
            all_days = list(range(1, dim+1))
            ax.set_xlim(0.5, dim+0.5)
            ax.set_ylim(-0.5, 5.5)
            ax.set_xticks(all_days)
            ax.set_xticklabels([str(d) for d in all_days], fontsize=6.5, color=TEXT_MUTED)
            ax.set_yticks(MOOD_SCORES)
            ax.set_yticklabels(["Tired/F**ked","Stressed","Normal","Good","Awesome"],
                               fontsize=7, color=TEXT_MUTED)
            ax.tick_params(axis="both", length=0)
            for sp in ax.spines.values(): sp.set_color(GRID_LINE)
            ax.grid(True, color=GRID_LINE, linewidth=0.4, alpha=0.5)

            self._pack_aligned_canvas(parent, fig, dim)

        except ImportError:
            self._fallback_mood_canvas(parent, moods, dim)

    def _fallback_mood_canvas(self, parent, moods, dim):
        cv = tk.Canvas(parent, bg=BG_CARD, height=120, highlightthickness=0)
        cv.pack(fill="x", padx=0, pady=4)
        cv.update_idletasks()
        lf, rf, tw = self._chart_margins(dim)
        W = cv.winfo_width() or tw or 900
        H, pl, pr, pt, pb = 110, lf * W, (1.0 - rf) * W, 10, 24
        for i,label in enumerate(["Tired/F**ked","Stressed","Normal","Good","Awesome"]):
            yy=pt+(4-i)/4*(H-pt-pb)
            cv.create_text(pl-4,yy,text=label,anchor="e",fill=TEXT_MUTED,font=FXS)
            cv.create_line(pl,yy,W-pr,yy,fill=GRID_LINE,dash=(2,4))
        xs,ys,cs=[],[],[]
        for d in range(1,dim+1):
            mood=moods.get(str(d))
            if mood in MOOD_LEVELS:
                idx=MOOD_LEVELS.index(mood)
                x = pl + (d - 0.5) / max(dim, 1) * (W - pl - pr)
                y = pt + (4 - MOOD_SCORES[idx]) / 4 * (H - pt - pb)
                xs.append(x); ys.append(y); cs.append(MOOD_COLORS[idx])
        if len(xs)>=2:
            pts=[]
            for x,y in zip(xs,ys): pts+=[x,y]
            cv.create_line(*pts,fill=ACCENT2,width=2,smooth=True)
        for x,y,c in zip(xs,ys,cs):
            cv.create_oval(x-5,y-5,x+5,y+5,fill=c,outline=BG_CARD,width=1)

    # ─── Targeted chart redraw (no grid flicker) ───────────────────────────────
    def _redraw_charts(self):
        mk      = getattr(self,"_chart_mk",     month_key(self.cur_year,self.cur_month))
        dim     = getattr(self,"_chart_dim",    calendar.monthrange(self.cur_year,self.cur_month)[1])
        habits  = getattr(self,"_chart_habits", self.data["habits"])
        is_bad  = getattr(self,"_chart_is_bad", False)
        c_color = getattr(self,"_chart_color",  "#4ADE80")
        records = (self.data["bad_records"] if is_bad else self.data["records"]).get(mk, {})
        moods   = self.data["moods"].get(mk, {})
        y_str, m_str = mk.split("-")
        day_pct = self._calc_day_pcts(habits, records, is_bad, int(y_str), int(m_str), dim)
        c_title = "Bad Habit Frequency" if is_bad else "Daily progress"
        c_sub   = "Days you gave in to a bad habit." if is_bad else "Your completed habits as a percentage of your daily goal."

        if hasattr(self,"_area_frame") and self._area_frame.winfo_exists():
            for w in self._area_frame.winfo_children(): w.destroy()
            self._draw_area_chart(self._area_frame, day_pct, dim, c_color, c_title, c_sub, is_bad)

        if not is_bad and hasattr(self,"_mg_frame") and self._mg_frame and self._mg_frame.winfo_exists():
            for w in self._mg_frame.winfo_children(): w.destroy()
            self._draw_mood_chart(self._mg_frame, moods, dim)

    # ─── Row hover ─────────────────────────────────────────────────────────────
    def _row_hover(self, G, grid_row, dim, color):
        # Colours that belong to checked cells / today tint / total pills — don't overwrite them
        _SKIP = {ACCENT, FAIL_CLR, WARN_CLR, GOOD_PILL, TODAY_TINT}
        for col in range(dim+2):
            w = G.grid_slaves(row=grid_row, column=col)
            if w:
                widget = w[0]
                if getattr(widget, "_is_pill", False):
                    continue
                try:
                    cur = widget.cget("bg")
                    if cur not in _SKIP:
                        widget.config(bg=color)
                except tk.TclError:
                    pass

    # ═══════════════════════════════════════════════════════════════════════════
    # Weight, schedule & percentage helpers
    # ═══════════════════════════════════════════════════════════════════════════
    def _habit_weight(self, habit, is_bad=False):
        """Return weight for a habit: 2 for important, 1 for normal."""
        wt_store = "bad_habit_weights" if is_bad else "habit_weights"
        return 2 if self.data[wt_store].get(habit, "norm") == "imp" else 1

    def _elapsed_days(self, year, month, dim):
        """Days elapsed in the viewed month (up to today for current month)."""
        if year == self.today.year and month == self.today.month:
            return self.today.day
        if (year, month) < (self.today.year, self.today.month):
            return dim
        return 0

    def _day_metrics(self, day, habits, records, is_bad, year, month, dim):
        """Return (sched_h, done_d, left_d, done_w, total_w, pct_d) for a day."""
        real_h  = [h for h in habits if not _is_separator(h)]
        sched_h = [h for h in real_h if day in self._sched_days(h, is_bad, year, month, dim)]
        done_d  = sum(1 for h in sched_h if records.get(h, {}).get(str(day), False))
        left_d  = len(sched_h) - done_d
        total_w = sum(self._habit_weight(h, is_bad) for h in sched_h)
        done_w  = sum(self._habit_weight(h, is_bad) for h in sched_h
                      if records.get(h, {}).get(str(day), False))
        pct_d   = round(done_w / total_w * 100) if total_w else 0
        return sched_h, done_d, left_d, done_w, total_w, pct_d

    def _calc_day_pcts(self, habits, records, is_bad, year, month, dim):
        """Return weighted, schedule-aware completion percentages for days 1..dim."""
        return [self._day_metrics(d, habits, records, is_bad, year, month, dim)[5]
                for d in range(1, dim + 1)]

    def _pill_style(self, habit, total, sched_count, is_bad):
        """Return (text, bg) for a habit's monthly total pill (based on full month)."""
        if sched_count <= 0:
            pill_bg = BG_CARD
        else:
            pct = round(total / sched_count * 100)
            if is_bad:
                # Bad habits: low count (<20%) green -> medium (20-49%) orange -> high (>=50%) red
                pill_bg = GOOD_PILL if pct < 20 else (WARN_CLR if pct < 50 else FAIL_CLR)
            else:
                # Good habits: low count (<34%) red -> medium (34-69%) orange -> high (>=70%) green
                pill_bg = GOOD_PILL if pct >= 70 else (WARN_CLR if pct >= 34 else FAIL_CLR)
        sc_store = "bad_habit_schedule" if is_bad else "habit_schedule"
        sc_type = self.data[sc_store].get(habit, {}).get("type", "daily")
        suffix = " P" if sc_type == "periodic" else (" W" if sc_type == "weekly" else "")
        return f"{total}{suffix}", pill_bg

    # ═══════════════════════════════════════════════════════════════════════════
    # Toggle helpers
    # ═══════════════════════════════════════════════════════════════════════════
    def _listbox_toggle_imp(self, idx, event, is_bad):
        """Right-click on sidebar list → show context menu to set imp/norm."""
        habits = self._habits_list()
        if idx < 0 or idx >= len(habits) or _is_separator(habits[idx]): return
        self.habit_listbox.selection_set(idx)
        self._show_habit_menu(event, habits[idx], is_bad)

    def _show_habit_menu(self, event, habit, is_bad):
        """Show context menu to set habit weight (important/normal) and schedule."""
        wt_store = "bad_habit_weights" if is_bad else "habit_weights"
        cur = self.data[wt_store].get(habit, "norm")

        menu = tk.Menu(self, tearoff=0,
                       bg="#1E1A2E", fg=TEXT_WHITE,
                       activebackground=ACCENT, activeforeground="white",
                       relief="flat", bd=0, font=FB)
        menu.add_command(
            label="⭐  Important  (2× weight)",
            command=lambda: self._set_imp(habit, "imp", is_bad),
            foreground=ACCENT2 if cur == "imp" else TEXT_WHITE)
        menu.add_command(
            label="◻  Normal  (1× weight)",
            command=lambda: self._set_imp(habit, "norm", is_bad),
            foreground=TEXT_WHITE if cur == "norm" else TEXT_MUTED)
        menu.add_separator()
        menu.add_command(
            label="🗓  Set Schedule…",
            command=lambda: self._show_schedule_dialog(habit, is_bad))
        menu.tk_popup(event.x_root, event.y_root)

    def _set_imp(self, habit, value, is_bad):
        """Set habit importance and refresh grid immediately."""
        wt_store = "bad_habit_weights" if is_bad else "habit_weights"
        self.data[wt_store][habit] = value
        save_data(self.data)
        self.refresh_grid()

    # ─── Schedule helpers ────────────────────────────────────────────────────
    def _sched_days(self, habit, is_bad, year, month, dim):
        """Return set of day-numbers (1..dim) on which this habit is scheduled."""
        sc_store = "bad_habit_schedule" if is_bad else "habit_schedule"
        sc = self.data[sc_store].get(habit, {})
        stype = sc.get("type", "daily")
        if stype == "daily":
            return set(range(1, dim + 1))
        elif stype == "weekly":
            days_of_week = set(sc.get("days", list(range(7))))  # 0=Mon..6=Sun
            result = set()
            for d in range(1, dim + 1):
                if datetime.date(year, month, d).weekday() in days_of_week:
                    result.add(d)
            return result
        elif stype == "periodic":
            every = max(1, int(sc.get("every", 1)))
            start = int(sc.get("start", 1))
            result = set()
            for d in range(1, dim + 1):
                if (d - start) % every == 0 and d >= start:
                    result.add(d)
            return result
        return set(range(1, dim + 1))

    def _show_schedule_dialog(self, habit, is_bad):
        """Open a dialog to set periodic or weekly schedule for a habit."""
        sc_store = "bad_habit_schedule" if is_bad else "habit_schedule"
        cur = self.data[sc_store].get(habit, {"type": "daily"})

        dlg = tk.Toplevel(self)
        dlg.title("Set Schedule")
        dlg.configure(bg=BG_CARD)
        dlg.resizable(False, False)
        dlg.grab_set()
        self.update_idletasks()
        px, py = self.winfo_rootx(), self.winfo_rooty()
        pw, ph = self.winfo_width(), self.winfo_height()
        dlg.geometry(f"400x500+{px + pw//2 - 200}+{py + ph//2 - 250}")

        # ── Button row pinned to BOTTOM first so it's always visible ────────
        def _save():
            st = stype_var.get()
            sc_new = {"type": st}
            if st == "periodic":
                try: sc_new["every"] = max(1, int(every_var.get()))
                except ValueError: sc_new["every"] = 2
                try: sc_new["start"] = max(1, int(start_var.get()))
                except ValueError: sc_new["start"] = 1
            elif st == "weekly":
                selected = [i for i, v in enumerate(day_vars) if v.get()]
                sc_new["days"] = selected if selected else list(range(7))
            if st == "daily":
                self.data[sc_store].pop(habit, None)
            else:
                self.data[sc_store][habit] = sc_new
            save_data(self.data)
            dlg.destroy()
            self.refresh_grid()

        btn_row = tk.Frame(dlg, bg=BG_CARD)
        btn_row.pack(side="bottom", fill="x", padx=16, pady=12)
        tk.Button(btn_row, text="Cancel", font=FB, bg=BG_HEADER, fg=TEXT_MUTED,
                  relief="flat", padx=18, pady=7, cursor="hand2",
                  command=dlg.destroy).pack(side="right", padx=(6,0))
        tk.Button(btn_row, text="Save", font=FB, bg=ACCENT, fg="white",
                  relief="flat", padx=18, pady=7, cursor="hand2",
                  command=_save).pack(side="right")

        tk.Frame(dlg, bg=GRID_LINE, height=1).pack(side="bottom", fill="x", padx=16, pady=(0,4))

        # ── Scrollable content area ──────────────────────────────────────────
        body = tk.Frame(dlg, bg=BG_CARD)
        body.pack(side="top", fill="both", expand=True)

        tk.Label(body, text="Schedule for:", font=FXS, bg=BG_CARD, fg=TEXT_MUTED
                 ).pack(anchor="w", padx=16, pady=(14, 0))
        tk.Label(body, text=habit, font=FB, bg=BG_CARD, fg=TEXT_WHITE
                 ).pack(anchor="w", padx=16, pady=(2, 10))

        tk.Frame(body, bg=GRID_LINE, height=1).pack(fill="x", padx=16, pady=(0,8))

        # Radio: Daily / Periodic / Weekly
        stype_var = tk.StringVar(value=cur.get("type", "daily"))
        radio_frame = tk.Frame(body, bg=BG_CARD)
        radio_frame.pack(fill="x", padx=16, pady=(0, 6))
        for label, val in [("Daily (default)", "daily"), ("Periodic (every N days)", "periodic"), ("Weekly (pick days)", "weekly")]:
            tk.Radiobutton(radio_frame, text=label, variable=stype_var, value=val,
                           bg=BG_CARD, fg=TEXT_WHITE, selectcolor=BG_DARK,
                           activebackground=BG_CARD, activeforeground=TEXT_WHITE,
                           font=FB).pack(anchor="w", pady=2)

        tk.Frame(body, bg=GRID_LINE, height=1).pack(fill="x", padx=16, pady=8)

        # ── Periodic sub-panel ──────────────────────────────────────────────
        per_frame = tk.Frame(body, bg=BG_CARD)
        per_frame.pack(fill="x", padx=16, pady=(0,4))
        tk.Label(per_frame, text="Every how many days:", font=FS, bg=BG_CARD, fg=TEXT_MUTED
                 ).grid(row=0, column=0, sticky="w")
        every_var = tk.StringVar(value=str(cur.get("every", 2)))
        tk.Spinbox(per_frame, from_=1, to=30, textvariable=every_var, width=5,
                   bg=BG_DARK, fg=TEXT_WHITE, buttonbackground=BG_HEADER,
                   relief="flat", font=FB).grid(row=0, column=1, padx=10)
        tk.Label(per_frame, text="Starting on day of month:", font=FS, bg=BG_CARD, fg=TEXT_MUTED
                 ).grid(row=1, column=0, sticky="w", pady=(6,0))
        start_var = tk.StringVar(value=str(cur.get("start", 1)))
        tk.Spinbox(per_frame, from_=1, to=31, textvariable=start_var, width=5,
                   bg=BG_DARK, fg=TEXT_WHITE, buttonbackground=BG_HEADER,
                   relief="flat", font=FB).grid(row=1, column=1, padx=10, pady=(6,0))

        tk.Frame(body, bg=GRID_LINE, height=1).pack(fill="x", padx=16, pady=8)

        # ── Weekly sub-panel ────────────────────────────────────────────────
        week_frame = tk.Frame(body, bg=BG_CARD)
        week_frame.pack(fill="x", padx=16)
        tk.Label(week_frame, text="Do on these days:", font=FS, bg=BG_CARD, fg=TEXT_MUTED
                 ).pack(anchor="w")
        DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        saved_days = set(cur.get("days", list(range(7))))
        day_vars = []
        day_row = tk.Frame(week_frame, bg=BG_CARD)
        day_row.pack(anchor="w", pady=(4,0))
        for i, name in enumerate(DAY_NAMES):
            v = tk.BooleanVar(value=i in saved_days)
            day_vars.append(v)
            tk.Checkbutton(day_row, text=name, variable=v,
                           bg=BG_CARD, fg=TEXT_WHITE, selectcolor=BG_DARK,
                           activebackground=BG_CARD, activeforeground=TEXT_WHITE,
                           font=FXS).pack(side="left", padx=2)

    def _toggle_cell(self, habit, day, var, cell_label, row_bg, dim, chk_accent):
        y, m = self.cur_year, self.cur_month
        today_d = self.today.day if (y == self.today.year and m == self.today.month) else -1
        is_today = (day == today_d)
        is_past = (y < self.today.year or 
                   (y == self.today.year and m < self.today.month) or
                   (y == self.today.year and m == self.today.month and day < self.today.day))

        if not is_today:
            if not self.allow_edit_past:
                if is_past:
                    self._notify_past_locked(f"🔒 Day {day} is locked (past date). Turn ON switch below to edit past tasks.")
                else:
                    self._notify_past_locked(f"Day {day} is in the future and cannot be marked yet.")
                return

        new_val = not var.get(); var.set(new_val)
        mk = month_key(self.cur_year, self.cur_month)
        is_bad = (self.active_tab == "bad")
        store  = "bad_records" if is_bad else "records"
        self.data[store].setdefault(mk,{}).setdefault(habit,{})[str(day)] = new_val
        save_data(self.data)

        today_d = self.today.day if self.cur_year==self.today.year and self.cur_month==self.today.month else -1
        unc_bg = TODAY_TINT if day==today_d else row_bg
        unc_fg = ACCENT2    if day==today_d else GRID_LINE
        cell_label.config(
            text="✓" if new_val else "·",
            font=("Segoe UI",10,"bold") if new_val else ("Segoe UI",12),
            bg=chk_accent if new_val else unc_bg,
            fg="white" if new_val else unc_fg,
        )

        records = self.data[store].get(mk, {})
        sched_d = self._sched_days(habit, is_bad, y, m, dim)
        total   = sum(1 for d in sched_d if records.get(habit,{}).get(str(d),False))
        pill_txt, pill_bg = self._pill_style(habit, total, len(sched_d), is_bad)
        if habit in self._pill_labels:
            self._pill_labels[habit].config(text=pill_txt, bg=pill_bg)

        # Update summary rows for this day
        habits = self._habits_list()
        n_habits = len(habits)
        _, done_d, left_d, _, _, pct_d = self._day_metrics(day, habits, records, is_bad, y, m, dim)

        if hasattr(self, "_left_labels") and day in self._left_labels:
            lbl = self._left_labels[day]
            if lbl.winfo_exists():
                if is_bad:
                    val_txt = str(done_d)
                    val_fg  = FAIL_CLR if done_d > 0 else TEXT_MUTED
                else:
                    val_txt = str(left_d)
                    val_fg  = "#4ADE80" if left_d == 0 else (WARN_CLR if left_d <= 2 else FAIL_CLR)
                lbl.config(text=val_txt if n_habits else "—", fg=val_fg)

        if hasattr(self, "_pct_labels") and day in self._pct_labels:
            lbl = self._pct_labels[day]
            if lbl.winfo_exists():
                if is_bad:
                    val_fg = FAIL_CLR if pct_d >= 50 else (WARN_CLR if pct_d > 0 else "#4ADE80")
                else:
                    val_fg = "#4ADE80" if pct_d >= 70 else (WARN_CLR if pct_d >= 40 else FAIL_CLR)
                lbl.config(text=f"{pct_d}%" if n_habits else "—", fg=val_fg)

        self._update_stats(records, self._habits_list(), dim, is_bad)
        self._redraw_charts()

    def _set_mood(self, mood, day):
        """Toggle mood for a day — no full grid refresh."""
        y, m = self.cur_year, self.cur_month
        today_d = self.today.day if (y == self.today.year and m == self.today.month) else -1
        is_today = (day == today_d)
        is_past = (y < self.today.year or 
                   (y == self.today.year and m < self.today.month) or
                   (y == self.today.year and m == self.today.month and day < self.today.day))

        if not is_today:
            if not self.allow_edit_past:
                if is_past:
                    self._notify_past_locked(f"🔒 Day {day} mood is locked (past date). Turn ON switch below to edit past mood.")
                else:
                    self._notify_past_locked(f"Day {day} is in the future.")
                return

        mk = month_key(self.cur_year, self.cur_month)
        m  = self.data["moods"].setdefault(mk, {})
        old_mood = m.get(str(day))
        if old_mood == mood:
            del m[str(day)]
            new_mood = None
        else:
            m[str(day)] = mood
            new_mood = mood
        save_data(self.data)

        # Update only the dot widgets for this day (no grid rebuild)
        dim = self._chart_dim if hasattr(self, "_chart_dim") else calendar.monthrange(self.cur_year,self.cur_month)[1]
        for mi, (mlabel, mcolor) in enumerate(zip(MOOD_LEVELS, MOOD_COLORS)):
            dot = self._mood_dots.get((day, mi))
            if dot and dot.winfo_exists():
                selected = (new_mood == mlabel)
                dot.config(text="●" if selected else "○",
                           fg=mcolor if selected else GRID_LINE)

        # Redraw only the mood chart
        if hasattr(self,"_mg_frame") and self._mg_frame and self._mg_frame.winfo_exists():
            moods = self.data["moods"].get(mk, {})
            for w in self._mg_frame.winfo_children(): w.destroy()
            self._draw_mood_chart(self._mg_frame, moods, dim)

    # ─── Past day editing switch helpers ───────────────────────────────────────
    def _build_past_edit_switch(self, G, crow, dim, is_bad):
        sw_card = tk.Frame(G, bg=BG_CARD, padx=16, pady=10)
        sw_card.grid(row=crow, column=0, columnspan=dim+2, sticky="ew", padx=0, pady=(8, 16))
        crow += 1

        info_col = tk.Frame(sw_card, bg=BG_CARD)
        info_col.pack(side="left", fill="x", expand=True)

        top_line = tk.Frame(info_col, bg=BG_CARD)
        top_line.pack(anchor="w")

        icon_char = "🔓" if self.allow_edit_past else "🔒"
        icon_fg   = "#10B981" if self.allow_edit_past else TEXT_MUTED
        self._sw_icon_lbl = tk.Label(top_line, text=icon_char, font=("Segoe UI", 12),
                                     bg=BG_CARD, fg=icon_fg)
        self._sw_icon_lbl.pack(side="left", padx=(0, 6))

        tk.Label(top_line, text="Allow editing previous days' tasks or mood",
                 font=("Segoe UI", 10, "bold"), bg=BG_CARD, fg=TEXT_WHITE).pack(side="left")

        desc_txt = ("ON — You can now edit past days' tasks and mood to correct errors/misclicks."
                    if self.allow_edit_past else
                    "OFF — Previous days are protected against accidental clicks. Turn ON to fix an error from yesterday.")
        desc_fg  = "#4ADE80" if self.allow_edit_past else TEXT_MUTED
        self._sw_desc_lbl = tk.Label(info_col, text=desc_txt, font=FS,
                                     bg=BG_CARD, fg=desc_fg)
        self._sw_desc_lbl.pack(anchor="w", pady=(2, 0))

        self._sw_notice_lbl = tk.Label(info_col, text="", font=("Segoe UI", 9, "bold"),
                                       bg=BG_CARD, fg=WARN_CLR)
        self._sw_notice_lbl.pack(anchor="w", pady=(2, 0))

        # Right side: Interactive Toggle Switch Button
        active_color = FAIL_CLR if is_bad else ACCENT
        btn_bg = active_color if self.allow_edit_past else "#252540"
        btn_fg = "white" if self.allow_edit_past else TEXT_MUTED
        btn_txt = "  ON  ●  " if self.allow_edit_past else "  ○  OFF  "

        self._sw_btn = tk.Button(
            sw_card, text=btn_txt, font=("Segoe UI", 9, "bold"),
            bg=btn_bg, fg=btn_fg, relief="flat", cursor="hand2",
            activebackground=active_color, activeforeground="white",
            padx=14, pady=6,
            command=self._toggle_allow_edit_past
        )
        self._sw_btn.pack(side="right", padx=6)
        return crow

    def _toggle_allow_edit_past(self):
        self.allow_edit_past = not self.allow_edit_past
        self.refresh_grid()

    def _notify_past_locked(self, msg):
        if hasattr(self, "_sw_notice_lbl") and self._sw_notice_lbl and self._sw_notice_lbl.winfo_exists():
            self._sw_notice_lbl.config(text=msg)
            self.after(3500, lambda: self._clear_past_notice(msg))
        if hasattr(self, "sidebar_lock_lbl") and self.sidebar_lock_lbl and self.sidebar_lock_lbl.winfo_exists():
            orig_text = self.sidebar_lock_lbl.cget("text")
            orig_fg   = self.sidebar_lock_lbl.cget("fg")
            self.sidebar_lock_lbl.config(text="⚠️ Past days locked!\nTurn switch ON to edit", fg=WARN_CLR)
            self.after(3500, lambda: self._restore_sidebar_lock_lbl(orig_text, orig_fg))

    def _clear_past_notice(self, msg):
        if hasattr(self, "_sw_notice_lbl") and self._sw_notice_lbl and self._sw_notice_lbl.winfo_exists():
            if self._sw_notice_lbl.cget("text") == msg:
                self._sw_notice_lbl.config(text="")

    def _restore_sidebar_lock_lbl(self, text, fg):
        if hasattr(self, "sidebar_lock_lbl") and self.sidebar_lock_lbl and self.sidebar_lock_lbl.winfo_exists():
            self.sidebar_lock_lbl.config(text=text, fg=fg)

    def _show_readme(self):
        """Show a concise guide to hidden / non-obvious features."""
        dlg = tk.Toplevel(self)
        dlg.title("Readme — Features & Tips")
        dlg.configure(bg=BG_CARD)
        dlg.resizable(False, False)
        dlg.grab_set()
        self.update_idletasks()
        px, py = self.winfo_rootx(), self.winfo_rooty()
        pw, ph = self.winfo_width(), self.winfo_height()
        W, H = 560, 580
        dlg.geometry(f"{W}x{H}+{px + pw//2 - W//2}+{py + ph//2 - H//2}")

        btn_row = tk.Frame(dlg, bg=BG_CARD)
        btn_row.pack(side="bottom", fill="x", padx=18, pady=12)
        tk.Button(btn_row, text="Got it", font=FB, bg=ACCENT, fg="white",
                  relief="flat", padx=20, pady=6, cursor="hand2",
                  command=dlg.destroy).pack(side="right")

        tk.Frame(dlg, bg=GRID_LINE, height=1).pack(side="bottom", fill="x", padx=18)

        hdr = tk.Frame(dlg, bg=BG_HEADER, pady=12, padx=18)
        hdr.pack(fill="x")
        tk.Label(hdr, text="📖  Hidden Features & Guide", font=("Segoe UI", 13, "bold"),
                 bg=BG_HEADER, fg=TEXT_WHITE).pack(anchor="w")

        cv = tk.Canvas(dlg, bg=BG_CARD, highlightthickness=0)
        sb = tk.Scrollbar(dlg, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(fill="both", expand=True, padx=(16, 4), pady=10)

        inner = tk.Frame(cv, bg=BG_CARD)
        cwin = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfig(cwin, width=e.width))
        def _scroll_readme(e):
            if cv.winfo_exists():
                cv.yview_scroll(int(-1 * (e.delta / 120)), "units")
            return "break"
        dlg.bind("<MouseWheel>", _scroll_readme)
 
        tips = [
            ("🟡  Section Dividers (YELLO)", "#FACC15",
             "To group tasks (e.g. Morning / Afternoon / Night), click '+ Add' and type YELLO. "
             "It creates a thin yellow separator bar you can drag anywhere in the left list — "
             "showing a crisp yellow divider line across the task grid (works in Good & Bad Habits). "
             "Dividers never count toward tasks left or percentages."),
            ("⭐  Important vs Normal Weights (Right-Click)", "#F87171",
             "Right-click any habit (in the left list or grid) and choose Important or Normal:\n"
             "• Important = 2× weight (dark-red row tint) — counts double in '% done', sidebar stats, and the daily progress graph.\n"
             "• Normal = 1× weight (default)."),
            ("🗓  Periodic & Weekly Schedules (Right-Click)", ACCENT2,
             "Right-click any habit → 'Set Schedule…' to pick Daily, Periodic (every N days), or Weekly (specific weekdays). "
             "Unscheduled days show a light-red '—' and are excluded from that day's percentage. "
             "Total pills show 'P' for Periodic or 'W' for Weekly."),
            ("⠿  Drag & Drop Reordering", TEXT_WHITE,
             "Click and drag any habit or YELLO divider up/down in the left sidebar list to reorder your routine."),
            ("🔒  Editing Past Days", "#10B981",
             "Past days are locked by default to prevent accidental clicks. "
             "Toggle the switch at the bottom of the grid (or click '🔒 Past: Locked' in the sidebar) to fix yesterday's tasks or mood."),
            ("🎨  Monthly TOTAL Column Colors", WARN_CLR,
             "Scored across the full month's scheduled days:\n"
             "• Good Habits: < 34% Red  ·  34–69% Orange  ·  ≥ 70% Green\n"
             "• Bad Habits: < 20% Green  ·  20–49% Orange  ·  ≥ 50% Red"),
            ("✨  Startup Quote Screen", ACCENT2,
             "Double-click anywhere on the quote screen to fade smoothly into the tracker. "
             "Add your own quotes to 'Hard Quotes.txt' (no numbering needed)."),
        ]
        for title, color, body_txt in tips:
            card = tk.Frame(inner, bg=BG_DARK, padx=12, pady=9)
            card.pack(fill="x", pady=5)
            tk.Label(card, text=title, font=("Segoe UI", 10, "bold"),
                     bg=BG_DARK, fg=color, anchor="w").pack(fill="x")
            tk.Label(card, text=body_txt, font=FS, bg=BG_DARK, fg=TEXT_MUTED,
                     justify="left", anchor="w", wraplength=485).pack(fill="x", pady=(3, 0))

    # ═══════════════════════════════════════════════════════════════════════════
    # Stats
    # ═══════════════════════════════════════════════════════════════════════════
    def _update_stats(self, records, habits, dim, is_bad=False):
        real_habits = [h for h in habits if not _is_separator(h)]
        elapsed = self._elapsed_days(self.cur_year, self.cur_month, dim)
        done = possible = done_w_sum = possible_w_sum = 0
        for d in range(1, elapsed + 1):
            sched_h, done_d, _, done_w, total_w, _ = self._day_metrics(
                d, real_habits, records, is_bad, self.cur_year, self.cur_month, dim
            )
            done += done_d
            possible += len(sched_h)
            done_w_sum += done_w
            possible_w_sum += total_w
        pct    = round(done_w_sum / possible_w_sum * 100) if possible_w_sum else 0
        streak = self._calc_streak(is_bad)
        def _habit_done_cnt(h):
            sd = self._sched_days(h, is_bad, self.cur_year, self.cur_month, dim)
            return sum(1 for d in sd if records.get(h, {}).get(str(d), False))
        best   = max(real_habits, key=_habit_done_cnt, default="—")
        bc     = _habit_done_cnt(best) if real_habits else 0
        if is_bad:
            self.stats_label.config(text=(
                f"⚠️  {done} bad acts\n"
                f"📉  {pct}% rate\n"
                f"😤  {streak}d streak\n"
                f"🔴  {best[:18]}\n"
                f"    ({bc} days)"
            ))
        else:
            self.stats_label.config(text=(
                f"✅  {done}/{possible}\n"
                f"📈  {pct}% done\n"
                f"🔥  {streak}d streak\n"
                f"🏆  {best[:18]}\n"
                f"    ({bc} days)"
            ))

    def _calc_streak(self, is_bad=False):
        raw_habits = self.data["bad_habits"] if is_bad else self.data["habits"]
        habits = [h for h in raw_habits if not _is_separator(h)]
        store  = "bad_records" if is_bad else "records"
        if not habits: return 0
        streak, date = 0, datetime.date.today()
        while True:
            rec  = self.data[store].get(month_key(date.year,date.month), {})
            done = sum(1 for h in habits if rec.get(h,{}).get(str(date.day),False))
            if done == 0: break
            streak += 1; date -= datetime.timedelta(days=1)
        return streak

    # ═══════════════════════════════════════════════════════════════════════════
    # Navigation
    # ═══════════════════════════════════════════════════════════════════════════
    def _prev_month(self):
        if self.cur_month==1: self.cur_month=12; self.cur_year-=1
        else: self.cur_month-=1
        self.refresh_grid()

    def _next_month(self):
        if self.cur_month==12: self.cur_month=1; self.cur_year+=1
        else: self.cur_month+=1
        self.refresh_grid()

    def _goto_today(self):
        self.cur_year=self.today.year; self.cur_month=self.today.month
        self.refresh_grid()

    # ═══════════════════════════════════════════════════════════════════════════
    # Habit management — Good tab
    # ═══════════════════════════════════════════════════════════════════════════
    def _add_habit(self):
        name = simpledialog.askstring("Add Habit","Habit name:",parent=self)
        if name and name.strip():
            cleaned = "YELLO" if _is_separator(name) else name.strip()
            self.data["habits"].append(cleaned); save_data(self.data); self.refresh_grid()

    def _rename_habit(self):
        sel = self.habit_listbox.curselection()
        if not sel: messagebox.showinfo("Select","Select a habit first.",parent=self); return
        idx,old = sel[0], self.data["habits"][sel[0]]
        if _is_separator(old): messagebox.showinfo("Divider","YELLO dividers cannot be renamed.",parent=self); return
        new = simpledialog.askstring("Rename","New name:",initialvalue=old,parent=self)
        if new and new.strip() and new.strip()!=old:
            new_n = new.strip()
            for mk in self.data["records"]:
                if old in self.data["records"][mk]:
                    self.data["records"][mk][new_n] = self.data["records"][mk].pop(old)
            for store in ("habit_weights", "habit_schedule"):
                if old in self.data[store]:
                    self.data[store][new_n] = self.data[store].pop(old)
            self.data["habits"][idx]=new_n; save_data(self.data); self.refresh_grid()

    def _remove_habit(self):
        sel = self.habit_listbox.curselection()
        if not sel: messagebox.showinfo("Select","Select a habit first.",parent=self); return
        name = self.data["habits"][sel[0]]
        label = "YELLO divider" if _is_separator(name) else f'"{name}"'
        if messagebox.askyesno("Remove",f'Remove {label}?',parent=self):
            self.data["habits"].pop(sel[0])
            if not _is_separator(name):
                for store in ("habit_weights", "habit_schedule"):
                    self.data[store].pop(name, None)
            save_data(self.data); self.refresh_grid()

    # ── Bad habits management ──────────────────────────────────────────────────
    def _add_bad_habit(self):
        name = simpledialog.askstring("Add Bad Habit","Bad habit name:",parent=self)
        if name and name.strip():
            cleaned = "YELLO" if _is_separator(name) else name.strip()
            self.data["bad_habits"].append(cleaned); save_data(self.data); self.refresh_grid()

    def _rename_bad_habit(self):
        sel = self.habit_listbox.curselection()
        if not sel: messagebox.showinfo("Select","Select a habit first.",parent=self); return
        idx,old = sel[0], self.data["bad_habits"][sel[0]]
        if _is_separator(old): messagebox.showinfo("Divider","YELLO dividers cannot be renamed.",parent=self); return
        new = simpledialog.askstring("Rename","New name:",initialvalue=old,parent=self)
        if new and new.strip() and new.strip()!=old:
            new_n = new.strip()
            for mk in self.data["bad_records"]:
                if old in self.data["bad_records"][mk]:
                    self.data["bad_records"][mk][new_n] = self.data["bad_records"][mk].pop(old)
            for store in ("bad_habit_weights", "bad_habit_schedule"):
                if old in self.data[store]:
                    self.data[store][new_n] = self.data[store].pop(old)
            self.data["bad_habits"][idx]=new_n; save_data(self.data); self.refresh_grid()

    def _remove_bad_habit(self):
        sel = self.habit_listbox.curselection()
        if not sel: messagebox.showinfo("Select","Select a habit first.",parent=self); return
        name = self.data["bad_habits"][sel[0]]
        label = "YELLO divider" if _is_separator(name) else f'"{name}"'
        if messagebox.askyesno("Remove",f'Remove {label}?',parent=self):
            self.data["bad_habits"].pop(sel[0])
            if not _is_separator(name):
                for store in ("bad_habit_weights", "bad_habit_schedule"):
                    self.data[store].pop(name, None)
            save_data(self.data); self.refresh_grid()

    # ═══════════════════════════════════════════════════════════════════════════
    # Notes tab
    # ═══════════════════════════════════════════════════════════════════════════
    def _build_notes_sidebar(self, parent):
        tk.Label(parent, text="NOTES", font=FH, bg=BG_CARD, fg="#F59E0B",
                 pady=14).pack(fill="x", padx=10)

        tk.Label(parent, text="Pages", font=FS, bg=BG_CARD, fg=TEXT_MUTED).pack(pady=(4,2))
        lf = tk.Frame(parent, bg=BG_CARD)
        lf.pack(fill="both", expand=True, padx=6)

        self.notes_listbox = tk.Listbox(
            lf, bg=BG_CARD, fg=TEXT_WHITE, font=("Segoe UI", 11),
            selectbackground="#F59E0B", selectforeground="white",
            relief="flat", activestyle="none", bd=0, highlightthickness=0, cursor="hand2",
        )
        self.notes_listbox.pack(fill="both", expand=True)
        self.notes_listbox.bind("<<ListboxSelect>>", self._on_note_select)

        bf = tk.Frame(parent, bg=BG_CARD, pady=8)
        bf.pack(fill="x", padx=6)
        for txt, cmd in [("+ New Page", self._add_note_page),
                         ("✎ Rename",   self._rename_note_page),
                         ("✕ Delete",   self._delete_note_page)]:
            tk.Button(bf, text=txt, command=cmd, font=FS,
                      bg=BG_DARK, fg=TEXT_WHITE, relief="flat", pady=5,
                      activebackground="#F59E0B", activeforeground="white",
                      cursor="hand2").pack(fill="x", pady=2)

        # populate list
        self._refresh_notes_list()

    def _refresh_notes_list(self):
        notes = self.data.get("notes", {})
        lb = self.notes_listbox
        lb.delete(0, "end")
        for title in notes.keys():
            lb.insert("end", f"  {title}")
        # select the active note if any
        active = getattr(self, "_active_note", None)
        if active and active in list(notes.keys()):
            idx = list(notes.keys()).index(active)
            lb.selection_clear(0, "end")
            lb.selection_set(idx)

    def _show_notes(self):
        """Replace scroll-area content with the notes editor."""
        for w in self.inner.winfo_children():
            w.destroy()
        self._update_canvas_width()

        notes = self.data.setdefault("notes", {})
        if not notes:
            # Create a default page
            notes["Page 1"] = ""
            save_data(self.data)

        # Pick active note
        if not hasattr(self, "_active_note") or self._active_note not in notes:
            self._active_note = next(iter(notes))

        self._refresh_notes_list()

        # ── Editor area ──────────────────────────────────────────────────────
        outer = tk.Frame(self.inner, bg=BG_DARK)
        outer.pack(fill="both", expand=True, padx=16, pady=12)

        # Title bar for the page
        title_row = tk.Frame(outer, bg=BG_CARD, padx=12, pady=8)
        title_row.pack(fill="x", pady=(0, 8))
        tk.Label(title_row, text="📝", font=("Segoe UI", 16), bg=BG_CARD, fg="#F59E0B").pack(side="left", padx=(0,8))
        self._note_title_lbl = tk.Label(
            title_row, text=self._active_note,
            font=("Segoe UI", 16, "bold"), bg=BG_CARD, fg=TEXT_WHITE, anchor="w")
        self._note_title_lbl.pack(side="left", fill="x", expand=True)
        tk.Label(title_row, text="auto-saved", font=FXS, bg=BG_CARD, fg=TEXT_MUTED).pack(side="right")

        # Text editor
        editor_frame = tk.Frame(outer, bg=BG_CARD, bd=0)
        editor_frame.pack(fill="both", expand=True)

        v_sb = tk.Scrollbar(editor_frame, orient="vertical", bg=BG_CARD)
        v_sb.pack(side="right", fill="y")

        self._note_editor = tk.Text(
            editor_frame,
            bg=BG_CARD, fg=TEXT_WHITE,
            insertbackground=ACCENT2,
            font=("Segoe UI", 12),
            relief="flat", bd=0,
            wrap="word",
            padx=16, pady=12,
            spacing1=4, spacing3=4,
            yscrollcommand=v_sb.set,
            highlightthickness=0,
        )
        self._note_editor.pack(fill="both", expand=True)
        v_sb.config(command=self._note_editor.yview)

        # Load content
        self._note_editor.insert("1.0", notes.get(self._active_note, ""))
        self._note_editor.bind("<KeyRelease>", self._autosave_note)

    def _autosave_note(self, event=None):
        if not hasattr(self, "_active_note"): return
        content = self._note_editor.get("1.0", "end-1c")
        self.data.setdefault("notes", {})[self._active_note] = content
        save_data(self.data)

    def _on_note_select(self, event=None):
        """Switch to the selected note page."""
        lb = self.notes_listbox
        sel = lb.curselection()
        if not sel: return
        # save current
        if hasattr(self, "_note_editor") and self._note_editor.winfo_exists():
            self._autosave_note()
        notes = self.data.get("notes", {})
        keys  = list(notes.keys())
        idx   = sel[0]
        if idx < len(keys):
            self._active_note = keys[idx]
            self._show_notes()

    def _add_note_page(self):
        name = simpledialog.askstring("New Page", "Page name:", parent=self)
        if not name or not name.strip(): return
        name = name.strip()
        self.data.setdefault("notes", {})[name] = ""
        self._active_note = name
        save_data(self.data)
        self._refresh_notes_list()
        self._show_notes()

    def _rename_note_page(self):
        lb = self.notes_listbox; sel = lb.curselection()
        if not sel: messagebox.showinfo("Select", "Select a page first.", parent=self); return
        notes = self.data.get("notes", {}); keys = list(notes.keys())
        old = keys[sel[0]]
        new = simpledialog.askstring("Rename", "New name:", initialvalue=old, parent=self)
        if not new or not new.strip() or new.strip() == old: return
        new = new.strip()
        # Rebuild dict preserving order
        self.data["notes"] = {(new if k==old else k): v for k, v in notes.items()}
        self._active_note = new
        save_data(self.data)
        self._refresh_notes_list()
        if hasattr(self, "_note_title_lbl") and self._note_title_lbl.winfo_exists():
            self._note_title_lbl.config(text=new)

    def _delete_note_page(self):
        lb = self.notes_listbox; sel = lb.curselection()
        if not sel: messagebox.showinfo("Select", "Select a page first.", parent=self); return
        notes = self.data.get("notes", {}); keys = list(notes.keys())
        name = keys[sel[0]]
        if not messagebox.askyesno("Delete", f'Delete page "{name}"?', parent=self): return
        del self.data["notes"][name]
        save_data(self.data)
        # pick new active note
        remaining = list(self.data["notes"].keys())
        if remaining:
            self._active_note = remaining[0]
            self._refresh_notes_list()
            self._show_notes()
        else:
            # no pages left — create one
            self.data["notes"]["Page 1"] = ""
            self._active_note = "Page 1"
            save_data(self.data)
            self._refresh_notes_list()
            self._show_notes()

    # Also handle refresh_grid when in notes tab
    def _notes_aware_refresh(self):
        if self.active_tab == "notes":
            self._show_notes()
        else:
            self.refresh_grid()

    # ═══════════════════════════════════════════════════════════════════════════
    # Misc
    # ═══════════════════════════════════════════════════════════════════════════
    def _save_goal(self):
        pass   # focus badge removed; kept to avoid AttributeError from old bindings

    def _on_close(self):
        # auto-save any open note before closing
        if self.active_tab == "notes" and hasattr(self, "_note_editor"):
            try: self._autosave_note()
            except Exception: pass
        save_data(self.data)
        self.destroy()
        sys.exit(0)

# ─── Entry point ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = HabitTrackerApp()
    app.mainloop()
