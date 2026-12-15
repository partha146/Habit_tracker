"""
Habit Tracker Desktop App  –  Optimized Edition
• Two habit tabs: Good Habits + Mood  |  Bad Habits (red chart) + Notes tab
• Zero-flicker pooled grid & persistent Matplotlib canvases (in-place artist updates)
• Pure-NumPy Fritsch-Carlson PCHIP curve interpolation (no SciPy overhead)
• Persistent per-tab views for instant tab switching & month navigation
• Smooth quote splash with background UI pre-warm & atomic JSON persistence
• Borderless work-area maximised window; taskbar/Alt+Tab via WS_EX_APPWINDOW
"""

import calendar
import colorsys
import ctypes
import datetime
import json
import os
import random
import re
import sys
import tkinter as tk
from tkinter import messagebox, simpledialog

import numpy as np

# ── Windows: declare DPI awareness BEFORE any window is created ───────────────
if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

# ─── Paths (works both from .py and PyInstaller .exe) ─────────────────────────
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    BUNDLE_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    BUNDLE_DIR = APP_DIR

DATA_FILE   = os.path.join(APP_DIR, "habit_data.json")
QUOTES_FILE = os.path.join(APP_DIR, "Hard Quotes.txt")
ICON_FILE   = os.path.join(APP_DIR, "app_icon.ico")
if not os.path.exists(ICON_FILE):
    _bundled_icon = os.path.join(BUNDLE_DIR, "app_icon.ico")
    if os.path.exists(_bundled_icon):
        ICON_FILE = _bundled_icon

# ─── Matplotlib lazy-cached import (imported once, reused everywhere) ─────────
_MPL_CACHE = None


def _get_mpl():
    global _MPL_CACHE
    if _MPL_CACHE is None:
        import matplotlib
        matplotlib.use("TkAgg")
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        _MPL_CACHE = (Figure, FigureCanvasTkAgg)
    return _MPL_CACHE


# ─── Pure-NumPy Fritsch-Carlson PCHIP smooth curve ─────────────────────────────
def _smooth_curve(xs, ys, n=400, ymin=None, ymax=None):
    """Monotonic piecewise cubic Hermite interpolation (matches PchipInterpolator)."""
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    m = len(xs)
    if m < 2:
        return xs, ys

    x_fine = np.linspace(xs[0], xs[-1], n)
    if m == 2:
        dx = xs[1] - xs[0]
        if dx == 0:
            y_fine = np.full_like(x_fine, ys[0])
        else:
            y_fine = ys[0] + (ys[1] - ys[0]) * ((x_fine - xs[0]) / dx)
    else:
        hk = np.diff(xs)
        mk = np.diff(ys) / np.where(hk == 0, 1.0, hk)
        d = np.zeros(m, dtype=float)

        # Interior slopes (weighted harmonic mean where monotonic)
        same_sign = (mk[:-1] * mk[1:]) > 0.0
        idx = np.where(same_sign)[0] + 1
        if len(idx):
            w1 = 2.0 * hk[idx] + hk[idx - 1]
            w2 = hk[idx] + 2.0 * hk[idx - 1]
            d[idx] = (w1 + w2) / (w1 / mk[idx - 1] + w2 / mk[idx])

        # Endpoint slopes (SciPy _edge_case formula)
        def _edge_slope(h0, h1, m0, m1):
            if h0 + h1 == 0:
                return 0.0
            val = ((2.0 * h0 + h1) * m0 - h0 * m1) / (h0 + h1)
            if np.sign(val) != np.sign(m0):
                return 0.0
            if np.sign(m0) != np.sign(m1) and abs(val) > abs(3.0 * m0):
                return 3.0 * m0
            return val

        d[0] = _edge_slope(hk[0], hk[1], mk[0], mk[1])
        d[-1] = _edge_slope(hk[-1], hk[-2], mk[-1], mk[-2])

        seg = np.clip(np.searchsorted(xs, x_fine, side="right") - 1, 0, m - 2)
        h = hk[seg]
        t = np.where(h == 0, 0.0, (x_fine - xs[seg]) / np.where(h == 0, 1.0, h))
        t2 = t * t
        t3 = t2 * t
        h00 = 2.0 * t3 - 3.0 * t2 + 1.0
        h10 = t3 - 2.0 * t2 + t
        h01 = -2.0 * t3 + 3.0 * t2
        h11 = t3 - t2
        y_fine = h00 * ys[seg] + h10 * h * d[seg] + h01 * ys[seg + 1] + h11 * h * d[seg + 1]

    if ymin is not None and ymax is not None:
        y_fine = np.clip(y_fine, ymin, ymax)
    return x_fine, y_fine


# ─── Persistence ──────────────────────────────────────────────────────────────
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
MOOD_YLABELS = ["Tired/F**ked", "Stressed", "Normal", "Good", "Awesome"]
MOOD_INDEX = {lvl: idx for idx, lvl in enumerate(MOOD_LEVELS)}


def load_quotes() -> list:
    """Load non-empty quotes from Hard Quotes.txt, stripping optional 'N. ' prefixes."""
    path = QUOTES_FILE
    if not os.path.exists(path):
        fallback = os.path.join(BUNDLE_DIR, "Hard Quotes.txt")
        if not os.path.exists(fallback):
            return []
        path = fallback
    quotes = []
    with open(path, "r", encoding="utf-8") as f:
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
        if 0.299 * r + 0.587 * g + 0.114 * b >= 150:
            return f"#{r:02X}{g:02X}{b:02X}"
    return "#F1F5F9"


def _default_data() -> dict:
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


def load_data() -> dict:
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                d.setdefault("habits",             DEFAULT_HABITS[:])
                d.setdefault("records",            {})
                d.setdefault("goal",               "Being Productive")
                d.setdefault("moods",              {})
                d.setdefault("bad_habits",         DEFAULT_BAD_HABITS[:])
                d.setdefault("bad_records",        {})
                d.setdefault("notes",              {})
                d.setdefault("habit_weights",      {})
                d.setdefault("bad_habit_weights",  {})
                d.setdefault("habit_schedule",     {})
                d.setdefault("bad_habit_schedule", {})
                return d
        except Exception:
            pass
    return _default_data()


def save_data(data: dict):
    """Atomically persist data to habit_data.json."""
    tmp_path = DATA_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, DATA_FILE)


def month_key(y: int, m: int) -> str:
    return f"{y}-{m:02d}"


def _is_separator(name: str) -> bool:
    """Return True if a habit entry is a 'YELLO' horizontal section divider."""
    return name.strip().upper() == "YELLO"


# ─── Palette & Typography ─────────────────────────────────────────────────────
BG_DARK    = "#0F0F1A"
BG_CARD    = "#1A1A2E"
BG_HEADER  = "#16213E"
ACCENT     = "#7C3AED"
ACCENT2    = "#A78BFA"
FAIL_CLR   = "#EF4444"
WARN_CLR   = "#F59E0B"
GOOD_PILL  = "#16A34A"
TEXT_WHITE = "#F1F5F9"
TEXT_MUTED = "#94A3B8"
GRID_LINE  = "#2D2D44"
ROW_ALT    = "#1E1E32"
ROW_HOVER  = "#252540"
TODAY_TINT = "#1E1245"
IMP_ROW    = "#2E1A1A"
IMP_HOVER  = "#4d2626"
NON_DO_FG  = "#F87171"
NOTE_CLR   = "#F59E0B"

FT  = ("Segoe UI", 22, "bold")
FH  = ("Segoe UI", 11, "bold")
FB  = ("Segoe UI", 10)
FS  = ("Segoe UI", 9)
FXS = ("Segoe UI", 7)
FEM = ("Segoe UI", 11)
FCHK = ("Segoe UI", 10, "bold")
FDOT = ("Segoe UI", 12)
FBOLD9 = ("Segoe UI", 9, "bold")
FPILL = ("Segoe UI", 10, "bold")

SIDEBAR_W = 195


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
        self.inner.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfig(self._cwin, width=e.width),
        )
        self._rows = []          # [(outer_frame, inner_widget, is_sep, base_bg), ...]
        self._visual_order = []  # current display order of indices
        self._selected = None
        self._last_signature = None

    def curselection(self):
        if self._selected is not None and 0 <= self._selected < len(self._rows):
            return (self._selected,)
        return ()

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
        sig = tuple((x, weights.get(x, "norm")) for x in items)
        if sig == self._last_signature:
            return
        self._last_signature = sig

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
                lbl = tk.Label(
                    rf, text=f"  {x}", font=FS, bg=base_bg,
                    fg=TEXT_WHITE, anchor="w", pady=2, cursor="hand2",
                )
                lbl.pack(fill="x")
                self._rows.append((rf, lbl, False, base_bg))
                widgets = (rf, lbl)
            for w in widgets:
                w.bind("<Button-1>",        lambda e, i=idx: on_press(i, e))
                w.bind("<B1-Motion>",       on_motion)
                w.bind("<ButtonRelease-1>", on_release)
                w.bind("<Button-3>",        lambda e, i=idx: on_rclick(i, e))
        self._visual_order = list(range(len(self._rows)))

    def invalidate(self):
        self._last_signature = None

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


# ─── Persistent Charts (update artists in-place, never recreate Figure) ───────
class _BaseChartWidget(tk.Frame):
    """Persistent Matplotlib FigureCanvasTkAgg aligned to grid day columns 1..dim."""

    def __init__(self, parent, margins_fn, title, subtitle, height_in, avg_color):
        super().__init__(parent, bg=BG_CARD)
        self._margins_fn = margins_fn
        self._height_in = height_in
        self._dim = 31
        self._last_dim = None
        self._align_after_id = None
        self._last_canvas_w = 0
        self._last_margins = None

        hdr = tk.Frame(self, bg=BG_CARD)
        hdr.pack(fill="x", padx=12, pady=(10, 0))
        tk.Label(
            hdr, text=title, font=("Segoe UI", 13, "bold"),
            bg=BG_CARD, fg=TEXT_WHITE,
        ).pack(side="left")
        self._avg_lbl = tk.Label(
            hdr, text="", font=("Segoe UI", 11),
            bg=BG_CARD, fg=avg_color,
        )
        self._avg_lbl.pack(side="right")
        tk.Label(
            self, text=subtitle, font=("Segoe UI", 8),
            bg=BG_CARD, fg=TEXT_MUTED,
        ).pack(anchor="w", padx=14)

        self._fig = None
        self._ax = None
        self._cv = None
        self._tk_w = None
        self._fill = None
        self._line = None
        self._scatter = None
        self._setup_figure()

    def _setup_figure(self):
        Figure, FigureCanvasTkAgg = _get_mpl()
        dpi = 90
        lf, rf, total_w = self._margins_fn(self._dim)
        fig = Figure(
            figsize=(max(6.0, total_w / dpi), self._height_in),
            dpi=dpi,
            facecolor=BG_CARD,
        )
        ax = fig.add_subplot(111, facecolor=BG_CARD)
        fig.subplots_adjust(left=lf, right=rf, top=0.92, bottom=0.14)
        self._last_margins = (round(lf, 4), round(rf, 4))

        cv = FigureCanvasTkAgg(fig, master=self)
        tk_w = cv.get_tk_widget()
        tk_w.configure(bg=BG_CARD, highlightthickness=0, bd=0)
        tk_w.pack(fill="x", padx=0, pady=(4, 10))
        tk_w.bind("<Configure>", self._on_canvas_configure)

        self._fig = fig
        self._ax = ax
        self._cv = cv
        self._tk_w = tk_w
        self._init_axes()

    def _init_axes(self):
        raise NotImplementedError

    def _on_canvas_configure(self, event):
        if event.width <= 10:
            return
        if abs(event.width - self._last_canvas_w) <= 1:
            return
        self._last_canvas_w = event.width
        if self._align_after_id is not None:
            self.after_cancel(self._align_after_id)
        self._align_after_id = self.after(35, self.sync_alignment)

    def sync_alignment(self):
        self._align_after_id = None
        if not self.winfo_exists() or self._fig is None:
            return
        lf, rf, _ = self._margins_fn(self._dim)
        key = (round(lf, 4), round(rf, 4))
        if key != self._last_margins:
            self._last_margins = key
            self._fig.subplots_adjust(left=lf, right=rf)
            self._cv.draw_idle()


class _AreaChartWidget(_BaseChartWidget):
    """Filled area chart for Daily progress / Bad Habit Frequency."""

    def __init__(self, parent, margins_fn, line_color, title, subtitle, is_bad=False):
        self._line_color = line_color
        self._is_bad = is_bad
        super().__init__(parent, margins_fn, title, subtitle, 2.8, line_color)

    def _init_axes(self):
        ax = self._ax
        self._line, = ax.plot([], [], color=self._line_color, linewidth=2.0, zorder=2)
        self._scatter = ax.scatter(
            [], [], color=self._line_color, s=30, zorder=3,
            edgecolors=BG_CARD, linewidths=0.8,
        )
        ax.set_ylim(-5, 108)
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.set_yticklabels(["0%", "25%", "50%", "75%", "100%"], fontsize=7, color=TEXT_MUTED)
        ax.tick_params(axis="both", length=0)
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.grid(axis="y", color=GRID_LINE, linewidth=0.5, alpha=0.6)
        ax.axhline(100, color=GRID_LINE, linewidth=0.5, linestyle="--", alpha=0.4)

    def update_data(self, day_pct: list, dim: int, elapsed: int):
        self._dim = dim
        avg = round(sum(day_pct[:elapsed]) / elapsed) if elapsed > 0 and day_pct else 0
        self._avg_lbl.config(text=f"{avg}% marked" if self._is_bad else f"{avg}% average")

        ax = self._ax
        if self._last_dim != dim:
            self._last_dim = dim
            xs_ticks = list(range(1, dim + 1))
            ax.set_xlim(0.5, dim + 0.5)
            ax.set_xticks(xs_ticks)
            ax.set_xticklabels([str(d) for d in xs_ticks], fontsize=6.5, color=TEXT_MUTED)

        xs = np.arange(1, dim + 1, dtype=float)
        ys = np.asarray(day_pct[:dim], dtype=float)
        x_fine, y_fine = _smooth_curve(xs, ys, n=400, ymin=0, ymax=100)

        if self._fill is not None:
            self._fill.remove()
        self._fill = ax.fill_between(
            x_fine, y_fine, alpha=0.22, color=self._line_color, zorder=1,
        )
        self._line.set_data(x_fine, y_fine)
        self._scatter.set_offsets(np.column_stack((xs, ys)))

        lf, rf, _ = self._margins_fn(dim)
        key = (round(lf, 4), round(rf, 4))
        if key != self._last_margins:
            self._last_margins = key
            self._fig.subplots_adjust(left=lf, right=rf)

        self._cv.draw_idle()


class _MoodChartWidget(_BaseChartWidget):
    """Filled area chart for daily mood scores."""

    def __init__(self, parent, margins_fn):
        super().__init__(
            parent, margins_fn,
            title="Mood Graph",
            subtitle="Your mood score per day (4=Awesome → 0=Tired/F**ked).",
            height_in=2.5,
            avg_color=ACCENT2,
        )

    def _init_axes(self):
        ax = self._ax
        self._line, = ax.plot([], [], color=ACCENT2, linewidth=2.2, zorder=2)
        self._scatter = ax.scatter(
            [], [], s=60, zorder=3,
            edgecolors=BG_CARD, linewidths=1,
        )
        self._scatter.set_array(None)
        ax.set_ylim(-0.5, 5.5)
        ax.set_yticks(MOOD_SCORES)
        ax.set_yticklabels(MOOD_YLABELS, fontsize=7, color=TEXT_MUTED)
        ax.tick_params(axis="both", length=0)
        for sp in ax.spines.values():
            sp.set_color(GRID_LINE)
        ax.grid(True, color=GRID_LINE, linewidth=0.4, alpha=0.5)

    def update_data(self, moods: dict, dim: int):
        self._dim = dim
        xs, ys, colors = [], [], []
        for d in range(1, dim + 1):
            mood = moods.get(str(d))
            idx = MOOD_INDEX.get(mood)
            if idx is not None:
                xs.append(d)
                ys.append(MOOD_SCORES[idx])
                colors.append(MOOD_COLORS[idx])

        if xs:
            avg_score = sum(ys) / len(ys)
            best_idx = min(range(len(MOOD_SCORES)), key=lambda i: abs(MOOD_SCORES[i] - avg_score))
            self._avg_lbl.config(text=f"avg: {MOOD_LEVELS[best_idx].split()[0]}")
        else:
            self._avg_lbl.config(text="")

        ax = self._ax
        if self._last_dim != dim:
            self._last_dim = dim
            all_days = list(range(1, dim + 1))
            ax.set_xlim(0.5, dim + 0.5)
            ax.set_xticks(all_days)
            ax.set_xticklabels([str(d) for d in all_days], fontsize=6.5, color=TEXT_MUTED)

        if self._fill is not None:
            self._fill.remove()
            self._fill = None

        if len(xs) >= 2:
            x_fine, y_fine = _smooth_curve(
                np.asarray(xs, dtype=float), np.asarray(ys, dtype=float),
                n=400, ymin=0, ymax=5,
            )
            self._fill = ax.fill_between(x_fine, y_fine, alpha=0.18, color=ACCENT2, zorder=1)
            self._line.set_data(x_fine, y_fine)
        else:
            self._line.set_data([], [])

        if xs:
            self._scatter.set_offsets(np.column_stack((xs, ys)))
            self._scatter.set_facecolors(colors)
        else:
            self._scatter.set_offsets(np.empty((0, 2)))
            self._scatter.set_facecolors([])

        lf, rf, _ = self._margins_fn(dim)
        key = (round(lf, 4), round(rf, 4))
        if key != self._last_margins:
            self._last_margins = key
            self._fig.subplots_adjust(left=lf, right=rf)

        self._cv.draw_idle()


# ─── Pooled Habit Tab View (Good or Bad) ─────────────────────────────────────
class _HabitTabView:
    """
    Holds persistent sidebar + scrollable grid for one habit tab ('good' or 'bad').
    Reuses all 31-day grid widgets, mood widgets, and Matplotlib figures across
    month navigation, clicks, and past-lock toggles — zero flicker!
    """

    def __init__(self, app, is_bad: bool):
        self.app = app
        self.is_bad = is_bad
        self.chk_accent = FAIL_CLR if is_bad else ACCENT
        self.wt_store = "bad_habit_weights" if is_bad else "habit_weights"
        self.sc_store = "bad_habit_schedule" if is_bad else "habit_schedule"
        self.rec_store = "bad_records" if is_bad else "records"

        self.sidebar_frame = tk.Frame(app.sidebar_host, bg=BG_CARD)
        self.content_frame = tk.Frame(app.content_host, bg=BG_DARK)

        self._drag_idx = None
        self._drag_ghost = None
        self._drag_target = None

        self._hovered_row = None
        self._row_meta = {}          # row_id -> (base_bg, hover_bg, [widgets...])
        self._leave_after_id = None

        self._built_habits_sig = None
        self._last_dim = 31
        self._cur_dim = 31
        self._cur_today_d = -1
        self._cur_mk = ""
        self._dirty = True
        self._lock_dirty = False

        # Pooled widget structures
        self._hdr_day_labels = {}    # d -> Label
        self._hdr_dow_labels = {}    # d -> Label
        self._habit_rows = []        # list of row dicts for current habit list
        self._cell_lookup = {}       # (habit, d) -> cell dict
        self._left_labels = {}       # d -> Label
        self._pct_labels = {}        # d -> Label
        self._mood_dots = {}         # (d, mi) -> Label
        self._mood_end_lbls = {}     # mi -> Label
        self._footer_widgets = []    # [(widget, row_offset, columnspan, grid_opts)]
        self._day_pct = []
        self._sched_cache = {}       # habit -> set[int]

        self._build_sidebar()
        self._build_scroll_area()
        self._build_grid_shell()

    def _habits(self):
        return self.app.data["bad_habits"] if self.is_bad else self.app.data["habits"]

    # ── Sidebar ───────────────────────────────────────────────────────────────
    def _build_sidebar(self):
        p = self.sidebar_frame
        is_bad = self.is_bad
        tk.Label(
            p, text="BAD HABITS" if is_bad else "HABITS",
            font=FH, bg=BG_CARD, fg=FAIL_CLR if is_bad else ACCENT2, pady=10,
        ).pack(fill="x", padx=10)

        lf = tk.Frame(p, bg=BG_CARD)
        lf.pack(fill="both", expand=True, padx=6)
        self.habit_listbox = _SidebarHabitList(lf, FAIL_CLR if is_bad else ACCENT)
        self.habit_listbox.pack(fill="both", expand=True)

        tk.Label(
            p, text="⠿ drag to reorder", font=("Segoe UI", 7),
            bg=BG_CARD, fg=GRID_LINE,
        ).pack(pady=(0, 1))

        bf = tk.Frame(p, bg=BG_CARD, pady=4)
        bf.pack(fill="x", padx=6)
        add_cmd    = self.app._add_bad_habit    if is_bad else self.app._add_habit
        rename_cmd = self.app._rename_bad_habit if is_bad else self.app._rename_habit
        remove_cmd = self.app._remove_bad_habit if is_bad else self.app._remove_habit
        for txt, cmd in [("+ Add", add_cmd), ("✎ Rename", rename_cmd), ("✕ Remove", remove_cmd)]:
            tk.Button(
                bf, text=txt, command=cmd, font=FS,
                bg=BG_DARK, fg=TEXT_WHITE, relief="flat", pady=4,
                activebackground=FAIL_CLR if is_bad else ACCENT,
                activeforeground="white", cursor="hand2",
            ).pack(fill="x", pady=1)

        tk.Label(p, text="THIS MONTH", font=FS, bg=BG_CARD, fg=TEXT_MUTED).pack(pady=(6, 2))
        self.stats_label = tk.Label(
            p, text="", font=FS, bg=BG_CARD,
            fg=FAIL_CLR if is_bad else ACCENT2, justify="left",
        )
        self.stats_label.pack(padx=10, fill="x")

        bottom_box = tk.Frame(p, bg=BG_CARD)
        bottom_box.pack(side="bottom", fill="x", padx=8, pady=(2, 8))

        self.sidebar_lock_lbl = tk.Label(
            bottom_box,
            text="🔒 Past: Locked",
            font=("Segoe UI", 8, "bold"),
            bg=BG_CARD, fg=TEXT_MUTED, cursor="hand2",
        )
        self.sidebar_lock_lbl.pack(pady=(0, 5))
        self.sidebar_lock_lbl.bind("<Button-1>", lambda e: self.app._toggle_allow_edit_past())

        tk.Button(
            bottom_box, text="📖  Readme", command=self.app._show_readme,
            font=("Segoe UI", 8, "bold"), bg=BG_DARK, fg=ACCENT2,
            relief="flat", pady=4,
            activebackground=FAIL_CLR if is_bad else ACCENT,
            activeforeground="white", cursor="hand2",
        ).pack(fill="x", padx=8)

    # ── Scroll Area ───────────────────────────────────────────────────────────
    def _build_scroll_area(self):
        p = self.content_frame
        self.canvas = tk.Canvas(p, bg=BG_DARK, highlightthickness=0)
        v_sb = tk.Scrollbar(p, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=v_sb.set)
        v_sb.pack(side="right", fill="y")
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=BG_DARK)
        self._cwin = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind("<Configure>", self._on_canvas_resize)

    def _on_canvas_resize(self, event):
        self._update_canvas_width(event.width)

    def _update_canvas_width(self, canvas_w=None):
        if canvas_w is None:
            canvas_w = self.canvas.winfo_width()
        if canvas_w <= 10:
            canvas_w = max(100, self.app.winfo_width() - SIDEBAR_W)
        dim = self._cur_dim
        content_min = 220 + dim * 32 + 70
        target_w = max(content_min, canvas_w)
        if getattr(self, "_last_cwin_w", None) != target_w:
            self._last_cwin_w = target_w
            self.canvas.itemconfig(self._cwin, width=target_w)

    # ── Grid Shell (built once) ───────────────────────────────────────────────
    def _build_grid_shell(self):
        G = tk.Frame(self.inner, bg=BG_DARK)
        G.pack(fill="x", padx=4, pady=4)
        self._grid_frame = G
        G.bind("<Leave>", self._on_grid_leave)

        G.columnconfigure(0, minsize=220, weight=0)
        for d in range(1, 32):
            G.columnconfigure(d, minsize=32, weight=1, uniform="days")
        G.columnconfigure(32, minsize=58, weight=0)

        # Row 0: Date header
        hdr_title = "BAD HABITS / TO AVOID" if self.is_bad else "HABIT / ROUTINE"
        tk.Label(
            G, text=hdr_title, font=FH, bg=BG_HEADER,
            fg=FAIL_CLR if self.is_bad else ACCENT2, anchor="w", padx=8,
        ).grid(row=0, column=0, sticky="ew", ipady=6)

        for d in range(1, 32):
            lbl = tk.Label(G, text=str(d), font=FS, bg=BG_HEADER, fg=TEXT_MUTED, anchor="center")
            lbl.grid(row=0, column=d, sticky="ew", padx=1, ipady=4)
            lbl._vis = None
            self._hdr_day_labels[d] = lbl

        self._total_hdr = tk.Label(G, text="TOTAL", font=FH, bg=BG_HEADER, fg=ACCENT2, anchor="center")
        self._total_hdr.grid(row=0, column=32, sticky="ew", padx=(4, 2), ipady=6)

        # Row 1: Day-letter row
        tk.Label(G, text="", bg=BG_HEADER).grid(row=1, column=0, sticky="ew")
        for d in range(1, 32):
            lbl = tk.Label(G, text="", font=FXS, bg=BG_HEADER, fg=TEXT_MUTED, anchor="center")
            lbl.grid(row=1, column=d, sticky="ew", padx=1, pady=(0, 3))
            lbl._vis = None
            self._hdr_dow_labels[d] = lbl
        self._dow_end_lbl = tk.Label(G, text="", bg=BG_HEADER)
        self._dow_end_lbl.grid(row=1, column=32, sticky="ew")

        # Row 2: Divider
        self._top_div = tk.Frame(G, bg=FAIL_CLR if self.is_bad else ACCENT, height=2)
        self._top_div.grid(row=2, column=0, columnspan=33, sticky="ew")

        # Row 3: Section banner
        banner_fr = tk.Frame(G, bg=BG_HEADER)
        banner_fr.grid(row=3, column=0, columnspan=33, sticky="ew", pady=(8, 0))
        tk.Label(
            banner_fr,
            text="BAD HABITS (mark when done)" if self.is_bad else "HABIT ROUTINE",
            font=FBOLD9, bg=BG_HEADER,
            fg=FAIL_CLR if self.is_bad else ACCENT, padx=10, pady=5,
        ).pack(side="left")
        self._banner_fr = banner_fr

        # Build persistent footer widgets (re-gridded at row = 4 + len(habits) when list changes)
        self._build_footer_widgets(G)

    def _build_footer_widgets(self, G):
        footer = []
        off = 0

        # Summary row 1: Tasks left / Bad acts
        left_title = tk.Label(
            G, text="Bad acts" if self.is_bad else "Tasks left",
            font=FS, bg=BG_HEADER, fg=TEXT_MUTED, anchor="w", padx=8,
        )
        footer.append((left_title, off, 0, 1, {"sticky": "ew", "ipady": 4}))
        for d in range(1, 32):
            lbl = tk.Label(G, text="—", font=FBOLD9, bg=BG_HEADER, fg=TEXT_MUTED, anchor="center")
            footer.append((lbl, off, d, 1, {"sticky": "ew", "padx": 1, "ipady": 4}))
            self._left_labels[d] = lbl
        left_end = tk.Label(G, text="", bg=BG_HEADER)
        footer.append((left_end, off, 32, 1, {"sticky": "ew"}))
        self._left_end_lbl = left_end
        off += 1

        # Summary row 2: % done / % slipped
        pct_title = tk.Label(
            G, text="% slipped" if self.is_bad else "% done",
            font=FS, bg=BG_HEADER, fg=TEXT_MUTED, anchor="w", padx=8,
        )
        footer.append((pct_title, off, 0, 1, {"sticky": "ew", "ipady": 4}))
        for d in range(1, 32):
            lbl = tk.Label(G, text="—", font=FBOLD9, bg=BG_HEADER, fg=TEXT_MUTED, anchor="center")
            footer.append((lbl, off, d, 1, {"sticky": "ew", "padx": 1, "ipady": 4}))
            self._pct_labels[d] = lbl
        pct_end = tk.Label(G, text="", bg=BG_HEADER)
        footer.append((pct_end, off, 32, 1, {"sticky": "ew"}))
        self._pct_end_lbl = pct_end
        off += 1

        # Divider + Area chart
        div1 = tk.Frame(G, bg=GRID_LINE, height=1)
        footer.append((div1, off, 0, 33, {"sticky": "ew"}))
        off += 1

        chart_color = "#FF4444" if self.is_bad else "#4ADE80"
        chart_title = "Bad Habit Frequency" if self.is_bad else "Daily progress"
        chart_sub   = (
            "Days you gave in to a bad habit."
            if self.is_bad else
            "Your completed habits as a percentage of your daily goal."
        )
        self._area_chart = _AreaChartWidget(
            G, self._chart_margins, chart_color, chart_title, chart_sub, self.is_bad,
        )
        footer.append((self._area_chart, off, 0, 33, {"sticky": "ew", "padx": 0, "pady": (0, 6)}))
        off += 1

        # Mood tracker (Good tab only)
        if not self.is_bad:
            div_m1 = tk.Frame(G, bg=GRID_LINE, height=1)
            footer.append((div_m1, off, 0, 33, {"sticky": "ew"}))
            off += 1

            mood_banner = tk.Frame(G, bg=BG_HEADER)
            tk.Label(
                mood_banner, text="MOOD TRACKER", font=FBOLD9,
                bg=BG_HEADER, fg=ACCENT, padx=10, pady=5,
            ).pack(side="left")
            footer.append((mood_banner, off, 0, 33, {"sticky": "ew", "pady": (8, 0)}))
            off += 1

            self._mood_row_base = off
            for mi, (mood, mcolor) in enumerate(zip(MOOD_LEVELS, MOOD_COLORS)):
                row_id = ("mood", mi)
                row_widgets = []
                mlbl = tk.Label(G, text=mood, font=FB, bg=BG_CARD, fg=mcolor, anchor="w", padx=8)
                mlbl._is_checked = False
                mlbl._is_today = False
                mlbl._is_pill = False
                mlbl.bind("<Enter>", lambda e, rid=row_id: self._set_hover_row(rid))
                footer.append((mlbl, off, 0, 1, {"sticky": "ew", "ipady": 4}))
                row_widgets.append(mlbl)

                for d in range(1, 32):
                    dot = tk.Label(G, text="○", font=FDOT, bg=BG_CARD, fg=GRID_LINE, anchor="center")
                    dot._is_checked = False
                    dot._is_today = False
                    dot._is_pill = False
                    dot._vis = ("○", BG_CARD, GRID_LINE, "arrow")
                    dot.bind("<Button-1>", lambda e, mo=mood, day=d: self._set_mood(mo, day))
                    dot.bind("<Enter>", lambda e, rid=row_id: self._set_hover_row(rid))
                    footer.append((dot, off, d, 1, {"sticky": "ew", "padx": 1, "pady": 2}))
                    self._mood_dots[(d, mi)] = dot
                    row_widgets.append(dot)

                end_lbl = tk.Label(G, text="", bg=BG_CARD)
                end_lbl._is_checked = False
                end_lbl._is_today = False
                end_lbl._is_pill = False
                end_lbl.bind("<Enter>", lambda e, rid=row_id: self._set_hover_row(rid))
                footer.append((end_lbl, off, 32, 1, {"sticky": "ew"}))
                self._mood_end_lbls[mi] = end_lbl
                row_widgets.append(end_lbl)

                self._row_meta[row_id] = (BG_CARD, ROW_HOVER, row_widgets)
                off += 1

            div_m2 = tk.Frame(G, bg=GRID_LINE, height=1)
            footer.append((div_m2, off, 0, 33, {"sticky": "ew"}))
            off += 1

            self._mood_chart = _MoodChartWidget(G, self._chart_margins)
            footer.append((self._mood_chart, off, 0, 33, {"sticky": "ew", "padx": 0, "pady": (0, 8)}))
            off += 1
        else:
            self._mood_chart = None

        # Bottom Switch: Allow editing previous days
        div_sw = tk.Frame(G, bg=GRID_LINE, height=1)
        footer.append((div_sw, off, 0, 33, {"sticky": "ew"}))
        off += 1

        sw_card = self._build_past_edit_switch_card(G)
        footer.append((sw_card, off, 0, 33, {"sticky": "ew", "padx": 0, "pady": (8, 16)}))
        off += 1

        self._footer_widgets = footer
        self._footer_gridded_base = None

    def _build_past_edit_switch_card(self, G):
        sw_card = tk.Frame(G, bg=BG_CARD, padx=16, pady=10)
        info_col = tk.Frame(sw_card, bg=BG_CARD)
        info_col.pack(side="left", fill="x", expand=True)

        top_line = tk.Frame(info_col, bg=BG_CARD)
        top_line.pack(anchor="w")

        self._sw_icon_lbl = tk.Label(
            top_line, text="🔒", font=("Segoe UI", 12), bg=BG_CARD, fg=TEXT_MUTED,
        )
        self._sw_icon_lbl.pack(side="left", padx=(0, 6))

        tk.Label(
            top_line, text="Allow editing previous days' tasks or mood",
            font=("Segoe UI", 10, "bold"), bg=BG_CARD, fg=TEXT_WHITE,
        ).pack(side="left")

        self._sw_desc_lbl = tk.Label(info_col, text="", font=FS, bg=BG_CARD, fg=TEXT_MUTED)
        self._sw_desc_lbl.pack(anchor="w", pady=(2, 0))

        self._sw_notice_lbl = tk.Label(
            info_col, text="", font=FBOLD9, bg=BG_CARD, fg=WARN_CLR,
        )
        self._sw_notice_lbl.pack(anchor="w", pady=(2, 0))

        self._sw_btn = tk.Button(
            sw_card, text="  ○  OFF  ", font=FBOLD9,
            bg="#252540", fg=TEXT_MUTED, relief="flat", cursor="hand2",
            activebackground=self.chk_accent, activeforeground="white",
            padx=14, pady=6, command=self.app._toggle_allow_edit_past,
        )
        self._sw_btn.pack(side="right", padx=6)
        return sw_card

    def _chart_margins(self, dim):
        """Return (left_frac, right_frac, total_w) measured directly from grid day columns."""
        G = self._grid_frame
        if G is not None and G.winfo_exists():
            total_w = G.winfo_width()
            if total_w > 10:
                x1, _, w1, _ = G.grid_bbox(1, 0)
                xd, _, wd, _ = G.grid_bbox(dim, 0)
                if wd > 0 and xd + wd > x1:
                    return x1 / total_w, (xd + wd) / total_w, total_w
        total_w = max(self.app.winfo_width() - SIDEBAR_W - 8, 1)
        return 220 / total_w, 1.0 - 58 / total_w, total_w

    # ── Fast Hover (zero grid_slaves, zero flicker) ───────────────────────────
    def _set_hover_row(self, row_id):
        if self._leave_after_id is not None:
            self.app.after_cancel(self._leave_after_id)
            self._leave_after_id = None
        if row_id == self._hovered_row:
            return
        if self._hovered_row is not None and self._hovered_row in self._row_meta:
            base_bg, _, widgets = self._row_meta[self._hovered_row]
            for w in widgets:
                if not w._is_checked and not w._is_today and not w._is_pill:
                    w.config(bg=base_bg)
        self._hovered_row = row_id
        if row_id is not None and row_id in self._row_meta:
            _, hover_bg, widgets = self._row_meta[row_id]
            for w in widgets:
                if not w._is_checked and not w._is_today and not w._is_pill:
                    w.config(bg=hover_bg)

    def _on_grid_leave(self, _event=None):
        if self._leave_after_id is not None:
            self.app.after_cancel(self._leave_after_id)
        self._leave_after_id = self.app.after(20, self._check_pointer_left_grid)

    def _check_pointer_left_grid(self):
        self._leave_after_id = None
        G = self._grid_frame
        if not G.winfo_exists():
            return
        try:
            px, py = G.winfo_pointerxy()
            w = G.winfo_containing(px, py)
            while w is not None:
                if w is G:
                    return
                w = w.master
        except Exception:
            pass
        self._set_hover_row(None)

    # ── Habit rows pool / rebuild only when habit list structure changes ──────
    def _ensure_habit_rows(self, habits):
        weights = self.app.data[self.wt_store]
        sig = tuple((h, weights.get(h, "norm")) for h in habits)
        if sig == self._built_habits_sig:
            return False

        self._set_hover_row(None)
        # Clear old habit rows & hover entries
        for row_info in self._habit_rows:
            for w in row_info["all_widgets"]:
                w.destroy()
        for k in [k for k in self._row_meta if isinstance(k, tuple) and k[0] == "habit"]:
            del self._row_meta[k]

        self._habit_rows = []
        self._cell_lookup = {}
        G = self._grid_frame
        crow = 4
        task_num = 0

        for idx, habit in enumerate(habits):
            if _is_separator(habit):
                sep = tk.Frame(G, bg="#4A4A28", height=2)
                sep.grid(row=crow, column=0, columnspan=33, sticky="ew", pady=0)
                self._habit_rows.append({
                    "is_sep": True,
                    "sep": sep,
                    "all_widgets": [sep],
                })
                crow += 1
                continue

            task_num += 1
            is_imp = weights.get(habit, "norm") == "imp"
            row_bg = IMP_ROW if is_imp else BG_CARD
            hover_bg = IMP_HOVER if is_imp else ROW_HOVER
            row_id = ("habit", idx)

            lbl = tk.Label(
                G, text=f"{task_num}. {habit}", font=FB,
                bg=row_bg, fg=TEXT_WHITE, anchor="w", padx=8, cursor="hand2",
            )
            lbl.grid(row=crow, column=0, sticky="ew", ipady=5)
            lbl._is_checked = False
            lbl._is_today = False
            lbl._is_pill = False
            lbl.bind("<Enter>", lambda e, rid=row_id: self._set_hover_row(rid))
            lbl.bind("<Button-3>", lambda e, h=habit: self.app._show_habit_menu(e, h, self.is_bad))

            cells = {}
            row_widgets = [lbl]
            for d in range(1, 32):
                cell = tk.Label(G, text="·", font=FDOT, bg=row_bg, fg=GRID_LINE, anchor="center")
                cell.grid(row=crow, column=d, sticky="ew", padx=1, pady=2)
                cell._is_checked = False
                cell._is_today = False
                cell._is_pill = False
                cell._is_sched = True
                cell._checked = False
                cell._row_bg = row_bg
                cell._vis = ("·", FDOT, row_bg, GRID_LINE, "arrow")
                cell.bind("<Enter>", lambda e, rid=row_id: self._set_hover_row(rid))
                cell.bind("<Button-1>", lambda e, h=habit, day=d: self._on_cell_click(h, day))
                cells[d] = cell
                self._cell_lookup[(habit, d)] = cell
                row_widgets.append(cell)

            pill = tk.Label(G, text="0", font=FPILL, bg=BG_CARD, fg="white", anchor="center")
            pill.grid(row=crow, column=32, sticky="ew", padx=(4, 2), pady=2)
            pill._is_checked = False
            pill._is_today = False
            pill._is_pill = True
            pill.bind("<Enter>", lambda e, rid=row_id: self._set_hover_row(rid))
            row_widgets.append(pill)

            self._row_meta[row_id] = (row_bg, hover_bg, row_widgets)
            self._habit_rows.append({
                "is_sep": False,
                "habit": habit,
                "row_bg": row_bg,
                "hover_bg": hover_bg,
                "lbl": lbl,
                "cells": cells,
                "pill": pill,
                "all_widgets": row_widgets,
            })
            crow += 1

        # Re-grid footer rows right below habit rows if base changed
        base_row = crow
        if self._footer_gridded_base != base_row:
            self._footer_gridded_base = base_row
            for widget, off, col, cspan, opts in self._footer_widgets:
                widget.grid(row=base_row + off, column=col, columnspan=cspan, **opts)

        self._built_habits_sig = sig
        self._last_dim = 31  # ensure column visibility syncs after rebuild
        return True

    def _sync_day_columns(self, dim: int):
        """Show columns 1..dim and hide columns dim+1..31 without destroying widgets."""
        if self._last_dim == dim:
            return
        G = self._grid_frame
        self._last_dim = dim

        for d in range(29, 32):
            show = d <= dim
            if show:
                G.columnconfigure(d, minsize=32, weight=1, uniform="days")
            else:
                G.columnconfigure(d, minsize=0, weight=0, uniform="")

            for w in (
                self._hdr_day_labels[d],
                self._hdr_dow_labels[d],
                self._left_labels[d],
                self._pct_labels[d],
            ):
                if show:
                    w.grid()
                else:
                    w.grid_remove()

            for row_info in self._habit_rows:
                if not row_info["is_sep"]:
                    c = row_info["cells"][d]
                    if show:
                        c.grid()
                    else:
                        c.grid_remove()

            if not self.is_bad:
                for mi in range(len(MOOD_LEVELS)):
                    dot = self._mood_dots[(d, mi)]
                    if show:
                        dot.grid()
                    else:
                        dot.grid_remove()

    # ── Sync Data (fast in-place update) ──────────────────────────────────────
    def mark_dirty(self):
        self._dirty = True
        self.habit_listbox.invalidate()

    def mark_lock_dirty(self):
        self._lock_dirty = True

    def sync_lock_state_only(self):
        """Update past-lock labels, button, and cell cursors in < 2ms (no rebuild!)."""
        self._lock_dirty = False
        allow = self.app.allow_edit_past
        if hasattr(self, "sidebar_lock_lbl") and self.sidebar_lock_lbl.winfo_exists():
            self.sidebar_lock_lbl.config(
                text="🔓 Past: Editable" if allow else "🔒 Past: Locked",
                fg="#10B981" if allow else TEXT_MUTED,
            )
        if hasattr(self, "_sw_icon_lbl") and self._sw_icon_lbl.winfo_exists():
            self._sw_icon_lbl.config(
                text="🔓" if allow else "🔒",
                fg="#10B981" if allow else TEXT_MUTED,
            )
            self._sw_desc_lbl.config(
                text=(
                    "ON — You can now edit past days' tasks and mood to correct errors/misclicks."
                    if allow else
                    "OFF — Previous days are protected against accidental clicks. Turn ON to fix an error from yesterday."
                ),
                fg="#4ADE80" if allow else TEXT_MUTED,
            )
            self._sw_btn.config(
                text="  ON  ●  " if allow else "  ○  OFF  ",
                bg=self.chk_accent if allow else "#252540",
                fg="white" if allow else TEXT_MUTED,
            )

        y, m = self.app.cur_year, self.app.cur_month
        dim = self._cur_dim
        today_d = self._cur_today_d
        for d in range(1, dim + 1):
            editable = self._is_day_editable(y, m, d, today_d)
            cur = "hand2" if editable else "arrow"
            for row_info in self._habit_rows:
                if row_info["is_sep"]:
                    continue
                cell = row_info["cells"][d]
                if cell._is_sched:
                    new_cur = "hand2" if (cell._checked or editable or d == today_d) else "arrow"
                    if cell._vis and cell._vis[4] != new_cur:
                        cell.config(cursor=new_cur)
                        cell._vis = (*cell._vis[:4], new_cur)
            if not self.is_bad:
                for mi in range(len(MOOD_LEVELS)):
                    dot = self._mood_dots[(d, mi)]
                    if dot._vis and dot._vis[3] != cur:
                        dot.config(cursor=cur)
                        dot._vis = (*dot._vis[:3], cur)

    def _is_day_editable(self, y, m, d, today_d):
        if y == self.app.today.year and m == self.app.today.month and d == today_d:
            return True
        if self.app.allow_edit_past:
            if (y, m, d) < (self.app.today.year, self.app.today.month, self.app.today.day):
                return True
        return False

    def refresh(self, force_habits=False):
        self.app.today = datetime.date.today()
        y, m = self.app.cur_year, self.app.cur_month
        dim = calendar.monthrange(y, m)[1]
        mk = month_key(y, m)
        today_d = self.app.today.day if (y == self.app.today.year and m == self.app.today.month) else -1

        self._cur_dim = dim
        self._cur_today_d = today_d
        self._cur_mk = mk
        self._dirty = False

        self.app.month_label.config(text=datetime.date(y, m, 1).strftime("%B  %Y"))

        habits = self._habits()
        records = self.app.data[self.rec_store].get(mk, {})
        moods = self.app.data["moods"].get(mk, {})

        if force_habits:
            self.habit_listbox.invalidate()
            self._built_habits_sig = None

        self.habit_listbox.populate(
            habits,
            self.app.data[self.wt_store],
            on_press=self._drag_start,
            on_motion=self._drag_motion,
            on_release=self._drag_drop,
            on_rclick=lambda idx, e: self._listbox_toggle_imp(idx, e),
        )

        self._set_hover_row(None)
        self._ensure_habit_rows(habits)
        self._sync_day_columns(dim)
        self._update_canvas_width()

        # Precompute schedules once for this month & tab
        real_habits = [h for h in habits if not _is_separator(h)]
        self._sched_cache = {
            h: self.app._sched_days(h, self.is_bad, y, m, dim)
            for h in real_habits
        }

        # Update headers (days 1..dim)
        first_wd = datetime.date(y, m, 1).weekday()
        dow_letters = ("M", "T", "W", "T", "F", "S", "S")
        for d in range(1, dim + 1):
            wd = (first_wd + d - 1) % 7
            is_today = (d == today_d)
            is_we = (wd >= 5)
            h_bg = ACCENT if is_today else BG_HEADER
            h_fg = "white" if is_today else (NON_DO_FG if is_we else TEXT_MUTED)
            h_font = FBOLD9 if is_today else FS
            h_vis = (str(d), h_font, h_bg, h_fg)
            hl = self._hdr_day_labels[d]
            if hl._vis != h_vis:
                hl._vis = h_vis
                hl.config(text=h_vis[0], font=h_font, bg=h_bg, fg=h_fg)

            dow_bg = TODAY_TINT if is_today else BG_HEADER
            dow_fg = NON_DO_FG if is_we else TEXT_MUTED
            dow_vis = (dow_letters[wd], dow_bg, dow_fg)
            dl = self._hdr_dow_labels[d]
            if dl._vis != dow_vis:
                dl._vis = dow_vis
                dl.config(text=dow_vis[0], bg=dow_bg, fg=dow_fg)

        # Update habit rows in-place
        for row_info in self._habit_rows:
            if row_info["is_sep"]:
                continue
            habit = row_info["habit"]
            row_bg = row_info["row_bg"]
            sched_days = self._sched_cache[habit]
            h_rec = records.get(habit, {})
            total = 0

            for d in range(1, dim + 1):
                cell = row_info["cells"][d]
                is_sched = d in sched_days
                checked = bool(h_rec.get(str(d), False)) if is_sched else False
                if checked:
                    total += 1
                cell._is_sched = is_sched
                cell._checked = checked
                self._apply_cell_visual(cell, is_sched, checked, d == today_d, row_bg, y, m, d, today_d)

            pill_txt, pill_bg = self.app._pill_style(habit, total, len(sched_days), self.is_bad)
            row_info["pill"].config(text=pill_txt, bg=pill_bg)

        # Update summary rows + compute day_pct using cached schedules
        n_habits = len(real_habits)
        day_pct = []
        for d in range(1, dim + 1):
            _, done_d, left_d, _, _, pct_d = self._day_metrics_fast(d, real_habits, records)
            day_pct.append(pct_d)
            self._update_summary_day(d, done_d, left_d, pct_d, n_habits, d == today_d)
        self._day_pct = day_pct

        # Update mood rows (Good tab)
        if not self.is_bad:
            for d in range(1, dim + 1):
                is_today = (d == today_d)
                editable = self._is_day_editable(y, m, d, today_d)
                day_mood = moods.get(str(d))
                dot_bg = TODAY_TINT if is_today else BG_CARD
                cur = "hand2" if editable else "arrow"
                for mi, (mlabel, mcolor) in enumerate(zip(MOOD_LEVELS, MOOD_COLORS)):
                    selected = (day_mood == mlabel)
                    dot = self._mood_dots[(d, mi)]
                    dot._is_today = is_today
                    m_txt = "●" if selected else "○"
                    m_fg = mcolor if selected else GRID_LINE
                    vis = (m_txt, dot_bg, m_fg, cur)
                    if dot._vis != vis:
                        dot._vis = vis
                        dot.config(text=m_txt, bg=dot_bg, fg=m_fg, cursor=cur)

        # Update past-edit switch & lock label
        self.sync_lock_state_only()

        # Update sidebar stats & charts
        self._update_stats(records, real_habits, dim)
        elapsed = self.app._elapsed_days(y, m, dim)
        self._area_chart.update_data(day_pct, dim, elapsed)
        if not self.is_bad and self._mood_chart is not None:
            self._mood_chart.update_data(moods, dim)

    def _apply_cell_visual(self, cell, is_sched, checked, is_today, row_bg, y, m, d, today_d):
        cell._is_checked = checked
        cell._is_today = is_today
        if not is_sched:
            vis = ("—", FDOT, row_bg, NON_DO_FG, "arrow")
        elif checked:
            vis = ("✓", FCHK, self.chk_accent, "white", "hand2")
        elif is_today:
            vis = ("·", FDOT, TODAY_TINT, ACCENT2, "hand2")
        else:
            editable = self._is_day_editable(y, m, d, today_d)
            vis = ("·", FDOT, row_bg, GRID_LINE, "hand2" if editable else "arrow")
        if cell._vis != vis:
            cell._vis = vis
            cell.config(text=vis[0], font=vis[1], bg=vis[2], fg=vis[3], cursor=vis[4])

    def _day_metrics_fast(self, day, real_habits, records):
        sched_h = [h for h in real_habits if day in self._sched_cache[h]]
        d_str = str(day)
        done_d = 0
        total_w = 0
        done_w = 0
        wt_map = self.app.data[self.wt_store]
        for h in sched_h:
            w = 2 if wt_map.get(h, "norm") == "imp" else 1
            total_w += w
            if records.get(h, {}).get(d_str, False):
                done_d += 1
                done_w += w
        left_d = len(sched_h) - done_d
        pct_d = round(done_w / total_w * 100) if total_w else 0
        return sched_h, done_d, left_d, done_w, total_w, pct_d

    def _update_summary_day(self, d, done_d, left_d, pct_d, n_habits, is_today):
        bg = TODAY_TINT if is_today else BG_HEADER
        if self.is_bad:
            l_txt = str(done_d)
            l_fg = FAIL_CLR if done_d > 0 else TEXT_MUTED
            p_fg = FAIL_CLR if pct_d >= 50 else (WARN_CLR if pct_d > 0 else "#4ADE80")
        else:
            l_txt = str(left_d)
            l_fg = "#4ADE80" if left_d == 0 else (WARN_CLR if left_d <= 2 else FAIL_CLR)
            p_fg = "#4ADE80" if pct_d >= 70 else (WARN_CLR if pct_d >= 40 else FAIL_CLR)

        self._left_labels[d].config(text=l_txt if n_habits else "—", bg=bg, fg=l_fg)
        self._pct_labels[d].config(text=f"{pct_d}%" if n_habits else "—", bg=bg, fg=p_fg)

    # ── Single-cell & single-mood incremental updates ─────────────────────────
    def _on_cell_click(self, habit: str, day: int):
        cell = self._cell_lookup.get((habit, day))
        if cell is None or not cell._is_sched:
            return

        y, m = self.app.cur_year, self.app.cur_month
        today_d = self.app.today.day if (y == self.app.today.year and m == self.app.today.month) else -1
        is_today = (day == today_d)
        is_past = (y, m, day) < (self.app.today.year, self.app.today.month, self.app.today.day)

        if not is_today and not self.app.allow_edit_past:
            if is_past:
                self._notify_past_locked(
                    f"🔒 Day {day} is locked (past date). Turn ON switch below to edit past tasks."
                )
            else:
                self._notify_past_locked(f"Day {day} is in the future and cannot be marked yet.")
            return

        new_val = not cell._checked
        cell._checked = new_val
        mk = month_key(y, m)
        self.app.data[self.rec_store].setdefault(mk, {}).setdefault(habit, {})[str(day)] = new_val
        save_data(self.app.data)

        self._apply_cell_visual(cell, True, new_val, is_today, cell._row_bg, y, m, day, today_d)

        records = self.app.data[self.rec_store].get(mk, {})
        sched_d = self._sched_cache.get(habit)
        if sched_d is None:
            sched_d = self.app._sched_days(habit, self.is_bad, y, m, self._cur_dim)
            self._sched_cache[habit] = sched_d

        h_rec = records.get(habit, {})
        total = sum(1 for d in sched_d if h_rec.get(str(d), False))
        pill_txt, pill_bg = self.app._pill_style(habit, total, len(sched_d), self.is_bad)
        for row_info in self._habit_rows:
            if not row_info["is_sep"] and row_info["habit"] == habit:
                row_info["pill"].config(text=pill_txt, bg=pill_bg)
                break

        real_habits = [h for h in self._habits() if not _is_separator(h)]
        _, done_d, left_d, _, _, pct_d = self._day_metrics_fast(day, real_habits, records)
        self._update_summary_day(day, done_d, left_d, pct_d, len(real_habits), is_today)

        if 1 <= day <= len(self._day_pct):
            self._day_pct[day - 1] = pct_d
        else:
            self._day_pct = [
                self._day_metrics_fast(d, real_habits, records)[5]
                for d in range(1, self._cur_dim + 1)
            ]

        self._update_stats(records, real_habits, self._cur_dim)
        elapsed = self.app._elapsed_days(y, m, self._cur_dim)
        self._area_chart.update_data(self._day_pct, self._cur_dim, elapsed)

    def _set_mood(self, mood: str, day: int):
        y, m = self.app.cur_year, self.app.cur_month
        today_d = self.app.today.day if (y == self.app.today.year and m == self.app.today.month) else -1
        is_today = (day == today_d)
        is_past = (y, m, day) < (self.app.today.year, self.app.today.month, self.app.today.day)

        if not is_today and not self.app.allow_edit_past:
            if is_past:
                self._notify_past_locked(
                    f"🔒 Day {day} mood is locked (past date). Turn ON switch below to edit past mood."
                )
            else:
                self._notify_past_locked(f"Day {day} is in the future.")
            return

        mk = month_key(y, m)
        moods = self.app.data["moods"].setdefault(mk, {})
        if moods.get(str(day)) == mood:
            del moods[str(day)]
            new_mood = None
        else:
            moods[str(day)] = mood
            new_mood = mood
        save_data(self.app.data)

        for mi, (mlabel, mcolor) in enumerate(zip(MOOD_LEVELS, MOOD_COLORS)):
            dot = self._mood_dots.get((day, mi))
            if dot and dot.winfo_exists():
                selected = (new_mood == mlabel)
                m_txt = "●" if selected else "○"
                m_fg = mcolor if selected else GRID_LINE
                dot.config(text=m_txt, fg=m_fg)
                if dot._vis:
                    dot._vis = (m_txt, dot._vis[1], m_fg, dot._vis[3])

        if self._mood_chart is not None:
            self._mood_chart.update_data(moods, self._cur_dim)

    def _notify_past_locked(self, msg: str):
        if hasattr(self, "_sw_notice_lbl") and self._sw_notice_lbl.winfo_exists():
            self._sw_notice_lbl.config(text=msg)
            self.app.after(3500, lambda: self._clear_past_notice(msg))
        if hasattr(self, "sidebar_lock_lbl") and self.sidebar_lock_lbl.winfo_exists():
            self.sidebar_lock_lbl.config(text="⚠️ Past days locked!\nTurn switch ON to edit", fg=WARN_CLR)
            self.app.after(3500, self._restore_sidebar_lock_lbl)

    def _clear_past_notice(self, msg: str):
        if hasattr(self, "_sw_notice_lbl") and self._sw_notice_lbl.winfo_exists():
            if self._sw_notice_lbl.cget("text") == msg:
                self._sw_notice_lbl.config(text="")

    def _restore_sidebar_lock_lbl(self):
        if hasattr(self, "sidebar_lock_lbl") and self.sidebar_lock_lbl.winfo_exists():
            allow = self.app.allow_edit_past
            self.sidebar_lock_lbl.config(
                text="🔓 Past: Editable" if allow else "🔒 Past: Locked",
                fg="#10B981" if allow else TEXT_MUTED,
            )

    def _update_stats(self, records, real_habits, dim):
        y, m = self.app.cur_year, self.app.cur_month
        elapsed = self.app._elapsed_days(y, m, dim)
        done = possible = done_w_sum = possible_w_sum = 0
        for d in range(1, elapsed + 1):
            sched_h, done_d, _, done_w, total_w, _ = self._day_metrics_fast(d, real_habits, records)
            done += done_d
            possible += len(sched_h)
            done_w_sum += done_w
            possible_w_sum += total_w

        pct = round(done_w_sum / possible_w_sum * 100) if possible_w_sum else 0
        streak = self.app._calc_streak(self.is_bad)

        def _habit_done_cnt(h):
            sd = self._sched_cache.get(h)
            if sd is None:
                sd = self.app._sched_days(h, self.is_bad, y, m, dim)
            h_rec = records.get(h, {})
            return sum(1 for d in sd if h_rec.get(str(d), False))

        best = max(real_habits, key=_habit_done_cnt, default="—")
        bc = _habit_done_cnt(best) if real_habits else 0
        if self.is_bad:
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

    # ── Sidebar Drag & Drop ───────────────────────────────────────────────────
    def _listbox_toggle_imp(self, idx, event):
        habits = self._habits()
        if idx < 0 or idx >= len(habits) or _is_separator(habits[idx]):
            return
        self.habit_listbox.selection_set(idx)
        self.app._show_habit_menu(event, habits[idx], self.is_bad)

    def _drag_start(self, idx, event):
        lb = self.habit_listbox
        h = self._habits()
        if idx < 0 or idx >= len(h):
            return
        self._drag_idx = idx
        self._drag_target = idx
        lb.selection_set(idx)
        ghost = tk.Toplevel(self.app)
        ghost.overrideredirect(True)
        ghost.attributes("-alpha", 0.80)
        ghost.attributes("-topmost", True)
        is_sep = _is_separator(h[idx])
        tk.Label(
            ghost,
            text="  ━━ YELLO ━━  " if is_sep else f"  {h[idx]}  ",
            font=FS,
            bg="#854D0E" if is_sep else ACCENT,
            fg="#FACC15" if is_sep else "white",
            relief="flat", padx=4, pady=4,
        ).pack()
        self._drag_ghost = ghost
        self._move_ghost(event)

    def _drag_motion(self, event):
        if self._drag_idx is None:
            return
        self._move_ghost(event)
        lb = self.habit_listbox
        h = self._habits()
        target = max(0, min(lb.index_at_y_root(event.y_root), len(h) - 1))
        if target != self._drag_target:
            self._drag_target = target
            lb.preview_move(self._drag_idx, target)

    def _drag_drop(self, event):
        if self._drag_idx is None:
            return
        if self._drag_ghost:
            self._drag_ghost.destroy()
            self._drag_ghost = None
        h = self._habits()
        target = self._drag_target if self._drag_target is not None else self._drag_idx
        if target != self._drag_idx:
            item = h.pop(self._drag_idx)
            h.insert(target, item)
            save_data(self.app.data)
            self.refresh(force_habits=True)
        else:
            self.habit_listbox.restore_order()
        self._drag_idx = None
        self._drag_target = None

    def _move_ghost(self, event):
        if self._drag_ghost:
            self._drag_ghost.geometry(f"+{event.x_root + 12}+{event.y_root - 10}")


# ─── Persistent Notes Tab View ────────────────────────────────────────────────
class _NotesTabView:
    """Persistent multi-page Notes tab with debounced autosave and instant page switching."""

    def __init__(self, app):
        self.app = app
        self.sidebar_frame = tk.Frame(app.sidebar_host, bg=BG_CARD)
        self.content_frame = tk.Frame(app.content_host, bg=BG_DARK)
        self._save_after_id = None
        self._active_note = None
        self._dirty_flag = False
        self._drag_idx = None
        self._drag_target = None
        self._drag_start_y = 0
        self._drag_active = False
        self._drag_ghost = None

        self._build_sidebar()
        self._build_editor()

    def _build_sidebar(self):
        p = self.sidebar_frame
        tk.Label(p, text="NOTES", font=FH, bg=BG_CARD, fg=NOTE_CLR, pady=14).pack(fill="x", padx=10)
        tk.Label(p, text="Pages", font=FS, bg=BG_CARD, fg=TEXT_MUTED).pack(pady=(4, 2))
        lf = tk.Frame(p, bg=BG_CARD)
        lf.pack(fill="both", expand=True, padx=6)

        self.notes_listbox = tk.Listbox(
            lf, bg=BG_CARD, fg=TEXT_WHITE, font=("Segoe UI", 11),
            selectbackground=NOTE_CLR, selectforeground="white",
            relief="flat", activestyle="none", bd=0, highlightthickness=0,
            cursor="hand2", exportselection=False,
        )
        self.notes_listbox.pack(fill="both", expand=True)
        self.notes_listbox.bind("<<ListboxSelect>>", self._on_note_select)
        self.notes_listbox.bind("<Button-1>",        self._drag_start)
        self.notes_listbox.bind("<B1-Motion>",       self._drag_motion)
        self.notes_listbox.bind("<ButtonRelease-1>", self._drag_drop)

        tk.Label(
            p, text="⠿ drag to reorder", font=("Segoe UI", 7),
            bg=BG_CARD, fg=GRID_LINE,
        ).pack(pady=(0, 1))

        bf = tk.Frame(p, bg=BG_CARD, pady=8)
        bf.pack(fill="x", padx=6)
        for txt, cmd in [
            ("+ New Page", self._add_note_page),
            ("✎ Rename",   self._rename_note_page),
            ("✕ Delete",   self._delete_note_page),
        ]:
            tk.Button(
                bf, text=txt, command=cmd, font=FS,
                bg=BG_DARK, fg=TEXT_WHITE, relief="flat", pady=5,
                activebackground=NOTE_CLR, activeforeground="white",
                cursor="hand2",
            ).pack(fill="x", pady=2)

    def _build_editor(self):
        outer = tk.Frame(self.content_frame, bg=BG_DARK)
        outer.pack(fill="both", expand=True, padx=16, pady=12)

        title_row = tk.Frame(outer, bg=BG_CARD, padx=12, pady=8)
        title_row.pack(fill="x", pady=(0, 8))
        tk.Label(title_row, text="📝", font=("Segoe UI", 16), bg=BG_CARD, fg=NOTE_CLR).pack(side="left", padx=(0, 8))
        self._note_title_lbl = tk.Label(
            title_row, text="", font=("Segoe UI", 16, "bold"),
            bg=BG_CARD, fg=TEXT_WHITE, anchor="w",
        )
        self._note_title_lbl.pack(side="left", fill="x", expand=True)
        self._save_status_lbl = tk.Label(title_row, text="auto-saved", font=FXS, bg=BG_CARD, fg=TEXT_MUTED)
        self._save_status_lbl.pack(side="right")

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
        self._note_editor.bind("<KeyRelease>", self._schedule_autosave)

    def show(self):
        notes = self.app.data.setdefault("notes", {})
        if not notes:
            notes["Page 1"] = ""
            save_data(self.app.data)
        if not self._active_note or self._active_note not in notes:
            self._active_note = next(iter(notes))
        self._refresh_notes_list()
        self._load_active_note_into_editor()

    def _refresh_notes_list(self):
        notes = self.app.data.get("notes", {})
        lb = self.notes_listbox
        lb.delete(0, "end")
        keys = list(notes.keys())
        for title in keys:
            lb.insert("end", f"  {title}")
        if self._active_note in keys:
            idx = keys.index(self._active_note)
            lb.selection_clear(0, "end")
            lb.selection_set(idx)

    def _load_active_note_into_editor(self):
        notes = self.app.data.get("notes", {})
        self._note_title_lbl.config(text=self._active_note or "")
        self._note_editor.delete("1.0", "end")
        self._note_editor.insert("1.0", notes.get(self._active_note, ""))
        self._dirty_flag = False
        self._save_status_lbl.config(text="auto-saved")

    def _schedule_autosave(self, _event=None):
        if not self._active_note:
            return
        self._dirty_flag = True
        self._save_status_lbl.config(text="saving…")
        if self._save_after_id is not None:
            self.app.after_cancel(self._save_after_id)
        self._save_after_id = self.app.after(350, self.flush_autosave)

    def _sync_dirty_to_data(self) -> bool:
        if self._save_after_id is not None:
            self.app.after_cancel(self._save_after_id)
            self._save_after_id = None
        if not self._active_note or not self._note_editor.winfo_exists():
            return False
        if not self._dirty_flag:
            return False
        content = self._note_editor.get("1.0", "end-1c")
        self.app.data.setdefault("notes", {})[self._active_note] = content
        self._dirty_flag = False
        if self._save_status_lbl.winfo_exists():
            self._save_status_lbl.config(text="auto-saved")
        return True

    def flush_autosave(self):
        if self._sync_dirty_to_data():
            save_data(self.app.data)

    def _select_note_idx(self, idx):
        keys = list(self.app.data.get("notes", {}).keys())
        if 0 <= idx < len(keys) and keys[idx] != self._active_note:
            self.flush_autosave()
            self._active_note = keys[idx]
            self._load_active_note_into_editor()

    def _on_note_select(self, _event=None):
        sel = self.notes_listbox.curselection()
        if sel:
            self._select_note_idx(sel[0])

    def _drag_start(self, event):
        lb = self.notes_listbox
        if lb.size() == 0:
            return "break"
        idx = lb.nearest(event.y)
        bbox = lb.bbox(idx)
        if bbox is None or event.y < bbox[1] or event.y > bbox[1] + bbox[3]:
            return "break"
        if self._drag_ghost:
            self._drag_ghost.destroy()
            self._drag_ghost = None
        self._drag_idx = idx
        self._drag_target = idx
        self._drag_start_y = event.y_root
        self._drag_active = False
        lb.focus_set()
        lb.selection_clear(0, "end")
        lb.selection_set(idx)
        self._select_note_idx(idx)
        return "break"

    def _drag_motion(self, event):
        if self._drag_idx is None:
            return "break"
        lb = self.notes_listbox
        count = lb.size()
        if count == 0:
            return "break"
        if not self._drag_active:
            if abs(event.y_root - self._drag_start_y) < 5:
                return "break"
            self._drag_active = True
            keys = list(self.app.data.get("notes", {}).keys())
            title = keys[self._drag_idx] if self._drag_idx < len(keys) else lb.get(self._drag_idx).strip()
            ghost = tk.Toplevel(self.app)
            ghost.overrideredirect(True)
            ghost.attributes("-alpha", 0.80)
            ghost.attributes("-topmost", True)
            tk.Label(
                ghost, text=f"  {title}  ", font=("Segoe UI", 11),
                bg=NOTE_CLR, fg="white", relief="flat", padx=4, pady=3,
            ).pack()
            self._drag_ghost = ghost
        self._move_ghost(event)
        target = max(0, min(lb.nearest(event.y), count - 1))
        if target != self._drag_target:
            text = lb.get(self._drag_target)
            lb.delete(self._drag_target)
            lb.insert(target, text)
            lb.selection_clear(0, "end")
            lb.selection_set(target)
            lb.see(target)
            self._drag_target = target
        return "break"

    def _drag_drop(self, _event):
        if self._drag_idx is None:
            return "break"
        if self._drag_ghost:
            self._drag_ghost.destroy()
            self._drag_ghost = None
        src = self._drag_idx
        dst = self._drag_target if self._drag_target is not None else src
        self._drag_idx = None
        self._drag_target = None
        self._drag_active = False
        if dst != src:
            self._sync_dirty_to_data()
            items = list(self.app.data.get("notes", {}).items())
            if 0 <= src < len(items) and 0 <= dst < len(items):
                moved = items.pop(src)
                items.insert(dst, moved)
                self.app.data["notes"] = dict(items)
                save_data(self.app.data)
        return "break"

    def _move_ghost(self, event):
        if self._drag_ghost:
            self._drag_ghost.geometry(f"+{event.x_root + 12}+{event.y_root - 10}")

    def _add_note_page(self):
        self.flush_autosave()
        name = simpledialog.askstring("New Page", "Page name:", parent=self.app)
        if not name or not name.strip():
            return
        name = name.strip()
        notes = self.app.data.setdefault("notes", {})
        if name in notes:
            messagebox.showinfo("Exists", f'Page "{name}" already exists.', parent=self.app)
            return
        notes[name] = ""
        self._active_note = name
        save_data(self.app.data)
        self._refresh_notes_list()
        self._load_active_note_into_editor()

    def _rename_note_page(self):
        sel = self.notes_listbox.curselection()
        if not sel:
            messagebox.showinfo("Select", "Select a page first.", parent=self.app)
            return
        self.flush_autosave()
        notes = self.app.data.get("notes", {})
        keys = list(notes.keys())
        old = keys[sel[0]]
        new = simpledialog.askstring("Rename", "New name:", initialvalue=old, parent=self.app)
        if not new or not new.strip() or new.strip() == old:
            return
        new = new.strip()
        if new in notes:
            messagebox.showinfo("Exists", f'Page "{new}" already exists.', parent=self.app)
            return
        self.app.data["notes"] = {(new if k == old else k): v for k, v in notes.items()}
        self._active_note = new
        save_data(self.app.data)
        self._refresh_notes_list()
        self._note_title_lbl.config(text=new)

    def _delete_note_page(self):
        sel = self.notes_listbox.curselection()
        if not sel:
            messagebox.showinfo("Select", "Select a page first.", parent=self.app)
            return
        notes = self.app.data.get("notes", {})
        keys = list(notes.keys())
        name = keys[sel[0]]
        if not messagebox.askyesno("Delete", f'Delete page "{name}"?', parent=self.app):
            return
        if self._save_after_id is not None:
            self.app.after_cancel(self._save_after_id)
            self._save_after_id = None
        self._dirty_flag = False
        del self.app.data["notes"][name]
        remaining = list(self.app.data["notes"].keys())
        if remaining:
            self._active_note = remaining[0]
        else:
            self.app.data["notes"]["Page 1"] = ""
            self._active_note = "Page 1"
        save_data(self.app.data)
        self._refresh_notes_list()
        self._load_active_note_into_editor()


# ─── Main window ──────────────────────────────────────────────────────────────
class HabitTrackerApp(tk.Tk):

    def __init__(self):
        super().__init__()
        self.data = load_data()
        self.today = datetime.date.today()
        self.cur_year = self.today.year
        self.cur_month = self.today.month
        self.active_tab = "good"      # "good" | "bad" | "notes"
        self.allow_edit_past = False

        self._drag_win_x = 0
        self._drag_win_y = 0
        self._is_maximized = True
        self._restore_geom = "1360x860"
        self._quote_splash = None
        self._main_ui_inited = False
        self._clock_last_str = None
        self._views = {}

        # Cache Win32 handles once instead of re-importing ctypes on every poll
        self._xbtn_held = {0x05: False, 0x06: False}
        self._win_pid = os.getpid()
        if sys.platform == "win32":
            import ctypes.wintypes as wt
            self._wt = wt
            self._user32 = ctypes.windll.user32
        else:
            self._wt = None
            self._user32 = None

        self.overrideredirect(True)
        self.configure(bg=BG_DARK)
        if os.path.exists(ICON_FILE):
            try:
                self.iconbitmap(ICON_FILE)
            except Exception:
                pass
        self._apply_maximized_geometry()

        quotes = load_quotes()
        if quotes:
            try:
                self.attributes("-alpha", 0.0)
            except tk.TclError:
                pass
            self.after(20, self._fix_taskbar)
            self._show_quote_splash(quotes)
        else:
            self._init_main_ui()
            self.after(30, self._fix_taskbar)

        self._schedule_midnight_refresh()

    # ── Win32 Work-Area Maximize & Taskbar Support ────────────────────────────
    def _get_work_area(self):
        """Return (x, y, w, h) of current monitor's work area (excluding taskbar)."""
        if sys.platform == "win32" and self._user32 is not None:
            try:
                class RECT(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
                class MONITORINFO(ctypes.Structure):
                    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT),
                                ("rcWork", RECT), ("dwFlags", ctypes.c_ulong)]
                hwnd = self._user32.GetParent(self.winfo_id()) or self.winfo_id()
                hmon = self._user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if self._user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    r = mi.rcWork
                    return r.left, r.top, r.right - r.left, r.bottom - r.top
            except Exception:
                pass
        return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()

    def _apply_maximized_geometry(self):
        x, y, w, h = self._get_work_area()
        self._is_maximized = True
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _win_drag_start(self, e):
        self._drag_win_x = e.x_root - self.winfo_x()
        self._drag_win_y = e.y_root - self.winfo_y()

    def _win_drag_move(self, e):
        if not self._is_maximized:
            self.geometry(f"+{e.x_root - self._drag_win_x}+{e.y_root - self._drag_win_y}")

    def _fix_taskbar(self):
        if sys.platform != "win32" or self._user32 is None:
            return
        try:
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            hwnd = self._user32.GetParent(self.winfo_id()) or self.winfo_id()
            style = self._user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            self._user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW)
            self._user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
            if self._quote_splash and self._quote_splash.winfo_exists():
                self._quote_splash.lift()
                self._quote_splash.focus_force()
        except Exception:
            pass

    def _win_minimise(self):
        if sys.platform == "win32" and self._user32 is not None:
            try:
                hwnd = self._user32.GetParent(self.winfo_id()) or self.winfo_id()
                self._user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
                return
            except Exception:
                pass
        self.iconify()

    def _win_toggle_max(self, _event=None):
        if self._is_maximized:
            self._is_maximized = False
            wx, wy, ww, wh = self._get_work_area()
            rw = min(1360, max(900, ww - 40))
            rh = min(860, max(620, wh - 40))
            rx = wx + (ww - rw) // 2
            ry = wy + (wh - rh) // 2
            self.geometry(f"{rw}x{rh}+{rx}+{ry}")
        else:
            self._apply_maximized_geometry()

    # ── Startup Splash & Background Pre-warm ──────────────────────────────────
    def _init_main_ui(self):
        if self._main_ui_inited:
            return
        self._main_ui_inited = True
        self._build_chrome()
        self.bind_all("<Alt-Left>", self._nav_back)
        self.bind_all("<Alt-Right>", self._nav_forward)
        self._poll_mouse_xbuttons()
        self._show_tab("good")

    def _reveal_main_behind_splash(self):
        """Build main UI silently behind the opaque splash screen."""
        self._init_main_ui()
        try:
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        if self._quote_splash and self._quote_splash.winfo_exists():
            self._quote_splash.lift()
            self._quote_splash.focus_force()

    def _show_quote_splash(self, quotes):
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
            splash.attributes("-topmost", True)
        except tk.TclError:
            pass

        center = tk.Frame(splash, bg=splash_bg)
        center.place(relx=0.5, rely=0.48, anchor="center")

        q_lbl = tk.Label(
            center,
            text=f'"{quote}"',
            font=("Segoe UI", 26, "bold"),
            fg=fg_color, bg=splash_bg,
            wraplength=max(500, int(sw * 0.68)),
            justify="center",
        )
        q_lbl.pack(padx=40, pady=20)

        hint_lbl = tk.Label(
            splash,
            text="double-click anywhere to continue",
            font=("Segoe UI", 10), fg="#475569", bg=splash_bg,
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
        self._fade_in_quote_splash(splash, step=1, total_steps=16)

    def _fade_in_quote_splash(self, splash, step=1, total_steps=16):
        """Smooth ~256ms fade-in; main UI builds AFTER fade-in completes so animation never stutters."""
        if not splash.winfo_exists() or getattr(splash, "_fading_out", False):
            return
        t = step / float(total_steps)
        alpha = min(1.0, 1.0 - (1.0 - t) ** 1.6)
        try:
            splash.attributes("-alpha", alpha)
        except tk.TclError:
            self._reveal_main_behind_splash()
            return
        if step >= total_steps:
            # Build main UI smoothly while splash sits fully opaque
            self.after(15, self._reveal_main_behind_splash)
            return
        self.after(16, lambda: self._fade_in_quote_splash(splash, step + 1, total_steps))

    def _fade_quote_splash(self, splash, step=None, total_steps=18):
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
        for tid in ("good", "bad"):
            if tid in self._views:
                self._views[tid].mark_dirty()
        self.refresh_grid()
        self._schedule_midnight_refresh()

    # ── Chrome & Tab Hosts ────────────────────────────────────────────────────
    def _build_chrome(self):
        top = tk.Frame(self, bg=BG_HEADER, pady=10)
        top.pack(fill="x")
        top.bind("<Button-1>", self._win_drag_start)
        top.bind("<B1-Motion>", self._win_drag_move)
        top.bind("<Double-Button-1>", self._win_toggle_max)

        # Window controls (right)
        ctrl = tk.Frame(top, bg=BG_HEADER)
        ctrl.pack(side="right", padx=8)
        tk.Button(
            ctrl, text=" ✕ ", command=self._on_close,
            font=("Segoe UI", 11), bg=BG_HEADER, fg="#FF5F57",
            activebackground="#FF5F57", activeforeground="white",
            relief="flat", cursor="hand2",
        ).pack(side="right", padx=2)
        tk.Button(
            ctrl, text=" ⛶ ", command=self._win_toggle_max,
            font=("Segoe UI", 11), bg=BG_HEADER, fg=TEXT_MUTED,
            activebackground=BG_CARD, activeforeground="white",
            relief="flat", cursor="hand2",
        ).pack(side="right", padx=2)
        tk.Button(
            ctrl, text=" — ", command=self._win_minimise,
            font=("Segoe UI", 11), bg=BG_HEADER, fg=TEXT_MUTED,
            activebackground=BG_CARD, activeforeground="white",
            relief="flat", cursor="hand2",
        ).pack(side="right", padx=2)

        # Month nav (right)
        nav = tk.Frame(top, bg=BG_HEADER)
        nav.pack(side="right", padx=(6, 18))
        tk.Button(
            nav, text="◀", command=self._prev_month, font=FH,
            bg=BG_CARD, fg=ACCENT2, relief="flat", padx=10, pady=4,
            activebackground=ACCENT, activeforeground="white", cursor="hand2",
        ).pack(side="left")
        self.month_label = tk.Label(nav, font=FH, bg=BG_HEADER, fg=TEXT_WHITE, width=14)
        self.month_label.pack(side="left", padx=8)
        tk.Button(
            nav, text="▶", command=self._next_month, font=FH,
            bg=BG_CARD, fg=ACCENT2, relief="flat", padx=10, pady=4,
            activebackground=ACCENT, activeforeground="white", cursor="hand2",
        ).pack(side="left")
        tk.Button(
            nav, text="Today", command=self._goto_today, font=FS,
            bg=ACCENT, fg="white", relief="flat", padx=8, pady=4,
            activebackground=ACCENT2, cursor="hand2",
        ).pack(side="left", padx=(12, 0))

        # Live 12h AM/PM clock
        self.clock_label = tk.Label(
            top, text="", font=("Segoe UI", 10, "bold"),
            bg=BG_CARD, fg=ACCENT2, padx=12, pady=5,
        )
        self.clock_label.pack(side="right", padx=(12, 14))
        self._tick_clock()

        # Title (left)
        tk.Label(top, text="✨", font=("Segoe UI", 20), bg=BG_HEADER, fg=ACCENT2).pack(side="left", padx=(18, 4))
        tk.Label(top, text="Being a Better Version of Me", font=FT, bg=BG_HEADER, fg=TEXT_WHITE).pack(side="left")

        # Tab buttons
        tab_bar = tk.Frame(top, bg=BG_HEADER)
        tab_bar.pack(side="left", padx=20)
        self._tab_btns = {}
        for tab_id, label in [("good", "🌟  Good Habits"), ("bad", "⚠️  Bad Habits"), ("notes", "📝  Notes")]:
            btn = tk.Button(
                tab_bar, text=label, font=FS, relief="flat", padx=12, pady=6, cursor="hand2",
                command=lambda t=tab_id: self._switch_tab(t),
            )
            btn.pack(side="left", padx=3)
            self._tab_btns[tab_id] = btn
        self._update_tab_styles()

        # Body hosts for persistent tab swapping
        body = tk.Frame(self, bg=BG_DARK)
        body.pack(fill="both", expand=True)

        self.sidebar_host = tk.Frame(body, bg=BG_CARD, width=180)
        self.sidebar_host.pack(side="left", fill="y")
        self.sidebar_host.pack_propagate(False)

        self.content_host = tk.Frame(body, bg=BG_DARK)
        self.content_host.pack(side="left", fill="both", expand=True)

        self.bind_all("<MouseWheel>", self._on_global_mousewheel)

    def _get_view(self, tab_id: str):
        if tab_id not in self._views:
            if tab_id == "notes":
                self._views[tab_id] = _NotesTabView(self)
            else:
                self._views[tab_id] = _HabitTabView(self, is_bad=(tab_id == "bad"))
        return self._views[tab_id]

    def _show_tab(self, tab_id: str):
        for tid, v in self._views.items():
            if tid != tab_id:
                v.sidebar_frame.pack_forget()
                v.content_frame.pack_forget()

        view = self._get_view(tab_id)
        view.sidebar_frame.pack(fill="both", expand=True)
        view.content_frame.pack(fill="both", expand=True)

        if tab_id == "notes":
            view.show()
        else:
            if view._dirty:
                view.refresh()
            elif view._lock_dirty:
                view.sync_lock_state_only()
            self.month_label.config(text=datetime.date(self.cur_year, self.cur_month, 1).strftime("%B  %Y"))

    def _switch_tab(self, tab_id: str):
        if self.active_tab == tab_id:
            return
        if self.active_tab == "notes" and "notes" in self._views:
            self._views["notes"].flush_autosave()
        self.active_tab = tab_id
        self._update_tab_styles()
        self._show_tab(tab_id)

    def _update_tab_styles(self):
        for tab_id, btn in self._tab_btns.items():
            if tab_id == self.active_tab:
                if tab_id == "notes":
                    btn.config(bg=NOTE_CLR, fg="white", activebackground="#D97706", activeforeground="white")
                elif tab_id == "bad":
                    btn.config(bg=FAIL_CLR, fg="white", activebackground="#DC2626", activeforeground="white")
                else:
                    btn.config(bg=ACCENT, fg="white", activebackground=ACCENT2, activeforeground="white")
            else:
                btn.config(bg=BG_CARD, fg=TEXT_MUTED, activebackground=BG_HEADER, activeforeground=TEXT_WHITE)

    # ── Keyboard / Mouse Side-Button Tab Navigation ───────────────────────────
    def _can_navigate_pages(self) -> bool:
        if self._quote_splash and self._quote_splash.winfo_exists():
            return False
        if self.grab_current() not in (None, self):
            return False
        return True

    def _step_tab(self, delta: int):
        if not self._can_navigate_pages():
            return
        order = ("good", "bad", "notes")
        idx = order.index(self.active_tab) if self.active_tab in order else 0
        self._switch_tab(order[(idx + delta) % len(order)])

    def _nav_back(self, _event=None):
        self._step_tab(-1)
        return "break"

    def _nav_forward(self, _event=None):
        self._step_tab(1)
        return "break"

    def _poll_mouse_xbuttons(self):
        """Lightweight adaptive polling for gaming mouse Back/Forward buttons."""
        if sys.platform != "win32" or self._user32 is None:
            return
        active = False
        try:
            fg = self._user32.GetForegroundWindow()
            fg_pid = self._wt.DWORD(0)
            if fg:
                self._user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
            active = (fg_pid.value == self._win_pid)
            for vk, fn in ((0x05, self._nav_back), (0x06, self._nav_forward)):
                st = self._user32.GetAsyncKeyState(vk)
                is_down = bool(st & 0x8000)
                tapped = bool(st & 0x0001)
                if active and not self._xbtn_held[vk] and (is_down or tapped):
                    self._xbtn_held[vk] = True
                    fn()
                elif not is_down:
                    self._xbtn_held[vk] = False
        except Exception:
            pass
        if self.winfo_exists():
            # 45ms when focused, 250ms when in background (near-zero idle CPU)
            self.after(45 if active else 250, self._poll_mouse_xbuttons)

    def _tick_clock(self):
        if hasattr(self, "clock_label") and self.clock_label.winfo_exists():
            now_str = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
            if now_str != self._clock_last_str:
                self._clock_last_str = now_str
                self.clock_label.config(text=f"🕒  {now_str}")
            self.after(1000, self._tick_clock)

    # ── Global Mouse Wheel (handles precision trackpads & clamps scroll) ──────
    def _on_global_mousewheel(self, event):
        if event.widget.winfo_toplevel() is not self or self.grab_current() not in (None, self):
            return
        delta = event.delta
        if delta == 0:
            return
        steps = -1 if delta > 0 else 1
        mag = max(1, abs(delta) // 120)
        units = steps * mag

        if self.active_tab == "notes":
            nv = self._views.get("notes")
            if nv and nv._note_editor.winfo_exists():
                nv._note_editor.yview_scroll(units, "units")
            return

        view = self._views.get(self.active_tab)
        if view is None:
            return

        lb = view.habit_listbox
        if lb is not None and lb.winfo_exists():
            lx, ly = lb.winfo_rootx(), lb.winfo_rooty()
            lw, lh = lb.winfo_width(), lb.winfo_height()
            if lx <= event.x_root <= lx + lw and ly <= event.y_root <= ly + lh:
                if lb.inner.winfo_height() > lb.canvas.winfo_height():
                    lb.canvas.yview_scroll(units, "units")
                return

        if view.inner.winfo_height() > view.canvas.winfo_height():
            view.canvas.yview_scroll(units, "units")

    # ── Grid & Navigation ─────────────────────────────────────────────────────
    def refresh_grid(self, force_habits=False):
        if self.active_tab == "notes":
            self._get_view("notes").show()
            return
        view = self._get_view(self.active_tab)
        view.refresh(force_habits=force_habits)

    def _mark_habit_tabs_dirty(self):
        for tid in ("good", "bad"):
            if tid in self._views:
                self._views[tid].mark_dirty()

    def _prev_month(self):
        if self.cur_month == 1:
            self.cur_month = 12
            self.cur_year -= 1
        else:
            self.cur_month -= 1
        self._mark_habit_tabs_dirty()
        if self.active_tab != "notes":
            self.refresh_grid()

    def _next_month(self):
        if self.cur_month == 12:
            self.cur_month = 1
            self.cur_year += 1
        else:
            self.cur_month += 1
        self._mark_habit_tabs_dirty()
        if self.active_tab != "notes":
            self.refresh_grid()

    def _goto_today(self):
        self.today = datetime.date.today()
        self.cur_year = self.today.year
        self.cur_month = self.today.month
        self._mark_habit_tabs_dirty()
        if self.active_tab != "notes":
            self.refresh_grid()

    def _toggle_allow_edit_past(self):
        self.allow_edit_past = not self.allow_edit_past
        for tid in ("good", "bad"):
            if tid in self._views:
                self._views[tid].mark_lock_dirty()
        if self.active_tab in ("good", "bad") and self.active_tab in self._views:
            self._views[self.active_tab].sync_lock_state_only()

    # ── Weight, Schedule & Stats Helpers ──────────────────────────────────────
    def _elapsed_days(self, year: int, month: int, dim: int) -> int:
        if year == self.today.year and month == self.today.month:
            return self.today.day
        if (year, month) < (self.today.year, self.today.month):
            return dim
        return 0

    def _sched_days(self, habit: str, is_bad: bool, year: int, month: int, dim: int) -> set:
        sc_store = "bad_habit_schedule" if is_bad else "habit_schedule"
        sc = self.data[sc_store].get(habit, {})
        stype = sc.get("type", "daily")
        if stype == "weekly":
            days_of_week = set(sc.get("days", list(range(7))))
            first_wd = datetime.date(year, month, 1).weekday()
            return {d for d in range(1, dim + 1) if ((first_wd + d - 1) % 7) in days_of_week}
        if stype == "periodic":
            every = max(1, int(sc.get("every", 1)))
            start = int(sc.get("start", 1))
            return {d for d in range(start, dim + 1, every) if d >= 1}
        return set(range(1, dim + 1))

    def _pill_style(self, habit: str, total: int, sched_count: int, is_bad: bool):
        if sched_count <= 0:
            pill_bg = BG_CARD
        else:
            pct = round(total / sched_count * 100)
            if is_bad:
                pill_bg = GOOD_PILL if pct < 20 else (WARN_CLR if pct < 50 else FAIL_CLR)
            else:
                pill_bg = GOOD_PILL if pct >= 70 else (WARN_CLR if pct >= 34 else FAIL_CLR)
        sc_store = "bad_habit_schedule" if is_bad else "habit_schedule"
        sc_type = self.data[sc_store].get(habit, {}).get("type", "daily")
        suffix = " P" if sc_type == "periodic" else (" W" if sc_type == "weekly" else "")
        return f"{total}{suffix}", pill_bg

    def _calc_streak(self, is_bad: bool = False) -> int:
        raw_habits = self.data["bad_habits"] if is_bad else self.data["habits"]
        habits = [h for h in raw_habits if not _is_separator(h)]
        store = "bad_records" if is_bad else "records"
        if not habits:
            return 0
        streak = 0
        date = self.today
        records_all = self.data[store]
        while True:
            rec = records_all.get(month_key(date.year, date.month), {})
            d_str = str(date.day)
            if not any(rec.get(h, {}).get(d_str, False) for h in habits):
                break
            streak += 1
            date -= datetime.timedelta(days=1)
        return streak

    # ── Context Menu & Schedule Dialog ────────────────────────────────────────
    def _show_habit_menu(self, event, habit: str, is_bad: bool):
        wt_store = "bad_habit_weights" if is_bad else "habit_weights"
        cur = self.data[wt_store].get(habit, "norm")

        menu = tk.Menu(
            self, tearoff=0, bg="#1E1A2E", fg=TEXT_WHITE,
            activebackground=ACCENT, activeforeground="white",
            relief="flat", bd=0, font=FB,
        )
        menu.add_command(
            label="⭐  Important  (2× weight)",
            command=lambda: self._set_imp(habit, "imp", is_bad),
            foreground=ACCENT2 if cur == "imp" else TEXT_WHITE,
        )
        menu.add_command(
            label="◻  Normal  (1× weight)",
            command=lambda: self._set_imp(habit, "norm", is_bad),
            foreground=TEXT_WHITE if cur == "norm" else TEXT_MUTED,
        )
        menu.add_separator()
        menu.add_command(
            label="🗓  Set Schedule…",
            command=lambda: self._show_schedule_dialog(habit, is_bad),
        )
        menu.tk_popup(event.x_root, event.y_root)

    def _set_imp(self, habit: str, value: str, is_bad: bool):
        wt_store = "bad_habit_weights" if is_bad else "habit_weights"
        self.data[wt_store][habit] = value
        save_data(self.data)
        tid = "bad" if is_bad else "good"
        if tid in self._views:
            self._views[tid].mark_dirty()
        if self.active_tab == tid:
            self.refresh_grid(force_habits=True)

    def _show_schedule_dialog(self, habit: str, is_bad: bool):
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
        dlg.geometry(f"400x500+{px + pw // 2 - 200}+{py + ph // 2 - 250}")

        def _save():
            st = stype_var.get()
            sc_new = {"type": st}
            if st == "periodic":
                try:
                    sc_new["every"] = max(1, int(every_var.get()))
                except ValueError:
                    sc_new["every"] = 2
                try:
                    sc_new["start"] = max(1, int(start_var.get()))
                except ValueError:
                    sc_new["start"] = 1
            elif st == "weekly":
                selected = [i for i, v in enumerate(day_vars) if v.get()]
                sc_new["days"] = selected if selected else list(range(7))
            if st == "daily":
                self.data[sc_store].pop(habit, None)
            else:
                self.data[sc_store][habit] = sc_new
            save_data(self.data)
            dlg.destroy()
            tid = "bad" if is_bad else "good"
            if tid in self._views:
                self._views[tid].mark_dirty()
            if self.active_tab == tid:
                self.refresh_grid()

        btn_row = tk.Frame(dlg, bg=BG_CARD)
        btn_row.pack(side="bottom", fill="x", padx=16, pady=12)
        tk.Button(
            btn_row, text="Cancel", font=FB, bg=BG_HEADER, fg=TEXT_MUTED,
            relief="flat", padx=18, pady=7, cursor="hand2", command=dlg.destroy,
        ).pack(side="right", padx=(6, 0))
        tk.Button(
            btn_row, text="Save", font=FB, bg=ACCENT, fg="white",
            relief="flat", padx=18, pady=7, cursor="hand2", command=_save,
        ).pack(side="right")

        tk.Frame(dlg, bg=GRID_LINE, height=1).pack(side="bottom", fill="x", padx=16, pady=(0, 4))

        body = tk.Frame(dlg, bg=BG_CARD)
        body.pack(side="top", fill="both", expand=True)

        tk.Label(body, text="Schedule for:", font=FXS, bg=BG_CARD, fg=TEXT_MUTED).pack(anchor="w", padx=16, pady=(14, 0))
        tk.Label(body, text=habit, font=FB, bg=BG_CARD, fg=TEXT_WHITE).pack(anchor="w", padx=16, pady=(2, 10))
        tk.Frame(body, bg=GRID_LINE, height=1).pack(fill="x", padx=16, pady=(0, 8))

        stype_var = tk.StringVar(value=cur.get("type", "daily"))
        radio_frame = tk.Frame(body, bg=BG_CARD)
        radio_frame.pack(fill="x", padx=16, pady=(0, 6))
        for label, val in [
            ("Daily (default)", "daily"),
            ("Periodic (every N days)", "periodic"),
            ("Weekly (pick days)", "weekly"),
        ]:
            tk.Radiobutton(
                radio_frame, text=label, variable=stype_var, value=val,
                bg=BG_CARD, fg=TEXT_WHITE, selectcolor=BG_DARK,
                activebackground=BG_CARD, activeforeground=TEXT_WHITE, font=FB,
            ).pack(anchor="w", pady=2)

        tk.Frame(body, bg=GRID_LINE, height=1).pack(fill="x", padx=16, pady=8)

        per_frame = tk.Frame(body, bg=BG_CARD)
        per_frame.pack(fill="x", padx=16, pady=(0, 4))
        tk.Label(per_frame, text="Every how many days:", font=FS, bg=BG_CARD, fg=TEXT_MUTED).grid(row=0, column=0, sticky="w")
        every_var = tk.StringVar(value=str(cur.get("every", 2)))
        tk.Spinbox(
            per_frame, from_=1, to=30, textvariable=every_var, width=5,
            bg=BG_DARK, fg=TEXT_WHITE, buttonbackground=BG_HEADER, relief="flat", font=FB,
        ).grid(row=0, column=1, padx=10)
        tk.Label(per_frame, text="Starting on day of month:", font=FS, bg=BG_CARD, fg=TEXT_MUTED).grid(row=1, column=0, sticky="w", pady=(6, 0))
        start_var = tk.StringVar(value=str(cur.get("start", 1)))
        tk.Spinbox(
            per_frame, from_=1, to=31, textvariable=start_var, width=5,
            bg=BG_DARK, fg=TEXT_WHITE, buttonbackground=BG_HEADER, relief="flat", font=FB,
        ).grid(row=1, column=1, padx=10, pady=(6, 0))

        tk.Frame(body, bg=GRID_LINE, height=1).pack(fill="x", padx=16, pady=8)

        week_frame = tk.Frame(body, bg=BG_CARD)
        week_frame.pack(fill="x", padx=16)
        tk.Label(week_frame, text="Do on these days:", font=FS, bg=BG_CARD, fg=TEXT_MUTED).pack(anchor="w")
        saved_days = set(cur.get("days", list(range(7))))
        day_vars = []
        day_row = tk.Frame(week_frame, bg=BG_CARD)
        day_row.pack(anchor="w", pady=(4, 0))
        for i, dname in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
            v = tk.BooleanVar(value=i in saved_days)
            day_vars.append(v)
            tk.Checkbutton(
                day_row, text=dname, variable=v,
                bg=BG_CARD, fg=TEXT_WHITE, selectcolor=BG_DARK,
                activebackground=BG_CARD, activeforeground=TEXT_WHITE, font=FXS,
            ).pack(side="left", padx=2)

    # ── Readme Dialog ─────────────────────────────────────────────────────────
    def _show_readme(self):
        dlg = tk.Toplevel(self)
        dlg.title("Readme — Features & Tips")
        dlg.configure(bg=BG_CARD)
        dlg.resizable(False, False)
        dlg.grab_set()
        self.update_idletasks()
        px, py = self.winfo_rootx(), self.winfo_rooty()
        pw, ph = self.winfo_width(), self.winfo_height()
        W, H = 560, 580
        dlg.geometry(f"{W}x{H}+{px + pw // 2 - W // 2}+{py + ph // 2 - H // 2}")

        btn_row = tk.Frame(dlg, bg=BG_CARD)
        btn_row.pack(side="bottom", fill="x", padx=18, pady=12)
        tk.Button(
            btn_row, text="Got it", font=FB, bg=ACCENT, fg="white",
            relief="flat", padx=20, pady=6, cursor="hand2", command=dlg.destroy,
        ).pack(side="right")

        tk.Frame(dlg, bg=GRID_LINE, height=1).pack(side="bottom", fill="x", padx=18)

        hdr = tk.Frame(dlg, bg=BG_HEADER, pady=12, padx=18)
        hdr.pack(fill="x")
        tk.Label(hdr, text="📖  Hidden Features & Guide", font=("Segoe UI", 13, "bold"), bg=BG_HEADER, fg=TEXT_WHITE).pack(anchor="w")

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
            if cv.winfo_exists() and e.delta != 0:
                cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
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
            tk.Label(card, text=title, font=("Segoe UI", 10, "bold"), bg=BG_DARK, fg=color, anchor="w").pack(fill="x")
            tk.Label(card, text=body_txt, font=FS, bg=BG_DARK, fg=TEXT_MUTED, justify="left", anchor="w", wraplength=485).pack(fill="x", pady=(3, 0))

    # ── Habit Management (shared logic for Good & Bad) ────────────────────────
    def _add_habit_for(self, is_bad: bool):
        list_key = "bad_habits" if is_bad else "habits"
        prompt = "Bad habit name:" if is_bad else "Habit name:"
        title = "Add Bad Habit" if is_bad else "Add Habit"
        name = simpledialog.askstring(title, prompt, parent=self)
        if not name or not name.strip():
            return
        cleaned = "YELLO" if _is_separator(name) else name.strip()
        if cleaned != "YELLO" and cleaned in self.data[list_key]:
            messagebox.showinfo("Exists", f'"{cleaned}" already exists.', parent=self)
            return
        self.data[list_key].append(cleaned)
        save_data(self.data)
        self.refresh_grid(force_habits=True)

    def _rename_habit_for(self, is_bad: bool):
        view = self._get_view("bad" if is_bad else "good")
        list_key = "bad_habits" if is_bad else "habits"
        rec_key = "bad_records" if is_bad else "records"
        wt_key = "bad_habit_weights" if is_bad else "habit_weights"
        sc_key = "bad_habit_schedule" if is_bad else "habit_schedule"

        sel = view.habit_listbox.curselection()
        if not sel:
            messagebox.showinfo("Select", "Select a habit first.", parent=self)
            return
        idx = sel[0]
        old = self.data[list_key][idx]
        if _is_separator(old):
            messagebox.showinfo("Divider", "YELLO dividers cannot be renamed.", parent=self)
            return
        new = simpledialog.askstring("Rename", "New name:", initialvalue=old, parent=self)
        if not new or not new.strip() or new.strip() == old:
            return
        new_n = new.strip()
        if new_n != "YELLO" and new_n in self.data[list_key]:
            messagebox.showinfo("Exists", f'"{new_n}" already exists.', parent=self)
            return
        for mk in self.data[rec_key]:
            if old in self.data[rec_key][mk]:
                self.data[rec_key][mk][new_n] = self.data[rec_key][mk].pop(old)
        for store in (wt_key, sc_key):
            if old in self.data[store]:
                self.data[store][new_n] = self.data[store].pop(old)
        self.data[list_key][idx] = new_n
        save_data(self.data)
        self.refresh_grid(force_habits=True)

    def _remove_habit_for(self, is_bad: bool):
        view = self._get_view("bad" if is_bad else "good")
        list_key = "bad_habits" if is_bad else "habits"
        wt_key = "bad_habit_weights" if is_bad else "habit_weights"
        sc_key = "bad_habit_schedule" if is_bad else "habit_schedule"

        sel = view.habit_listbox.curselection()
        if not sel:
            messagebox.showinfo("Select", "Select a habit first.", parent=self)
            return
        name = self.data[list_key][sel[0]]
        label = "YELLO divider" if _is_separator(name) else f'"{name}"'
        if messagebox.askyesno("Remove", f"Remove {label}?", parent=self):
            self.data[list_key].pop(sel[0])
            if not _is_separator(name):
                for store in (wt_key, sc_key):
                    self.data[store].pop(name, None)
            save_data(self.data)
            self.refresh_grid(force_habits=True)

    def _add_habit(self):         self._add_habit_for(False)
    def _rename_habit(self):      self._rename_habit_for(False)
    def _remove_habit(self):      self._remove_habit_for(False)
    def _add_bad_habit(self):     self._add_habit_for(True)
    def _rename_bad_habit(self):  self._rename_habit_for(True)
    def _remove_bad_habit(self):  self._remove_habit_for(True)

    # ── Misc & Exit ───────────────────────────────────────────────────────────
    def _save_goal(self):
        pass

    def _on_close(self):
        if "notes" in self._views:
            try:
                self._views["notes"].flush_autosave()
            except Exception:
                pass
        save_data(self.data)
        self.destroy()
        sys.exit(0)


# ─── Entry point ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = HabitTrackerApp()
    app.mainloop()
