# -*- coding: utf-8 -*-
import os
import sys
import io
import struct
import numpy as np
import tkinter as tk
from tkinter import filedialog, ttk, messagebox
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.patches import Circle as MplCircle
from scipy.signal import find_peaks
import skrf as rf

Z0 = 50.0  # impedancja charakterystyczna [Ohm]
C_LIGHT = 299792458.0  # Prędkość światła [m/s]

if getattr(sys, 'frozen', False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

# --------------------------
# Ikona programu - pełny wykres Smitha (siatka + okrąg brzegowy), bez napisu.
# Rysowany zawsze w wysokiej rozdzielczości (supersampling), a potem skalowany w dół
# wysokiej jakości resamplingiem (Pillow/LANCZOS) - dzięki temu krawędzie są gładkie,
# a grubość linii jest dobrana względem DOCELOWEGO rozmiaru, więc siatka pozostaje
# widoczna nawet przy 16/32 px na pasku zadań (a nie rozmywa się w jednolitą plamę).
# --------------------------
_ICON_SUPERSAMPLE = 4  # ile razy większa rozdzielczość renderu niż finalny rozmiar ikony
_ICON_DPI = 100.0


def _draw_smith_icon(ax, target_px, scale):
    """Rysuje pełną siatkę wykresu Smitha na przekazanych osiach (bez tła figury).
    `target_px` to docelowy (finalny) rozmiar ikony w pikselach, a `scale` to
    mnożnik przeliczający docelowe piksele na punkty linii w rozdzielczości renderu
    (żeby po downscale'u grubość linii odpowiadała `target_px`, a nie rozdzielczości renderu)."""
    boundary_color = "#0d3b66"
    grid_color = "#2e75b6"
    # Grubości dobrane tak, by pozostały widoczne nawet po przeskalowaniu do 16 px.
    lw_boundary = max(1.6, target_px * 0.11) * scale
    lw_grid = max(0.9, target_px * 0.055) * scale

    boundary = MplCircle((0.0, 0.0), 1.0, edgecolor=boundary_color, facecolor="white", linewidth=lw_boundary)
    ax.add_patch(boundary)

    clip_patch = MplCircle((0.0, 0.0), 1.0, transform=ax.transData)
    for r in [0.2, 0.5, 1.0, 2.0]:
        cx, rad = r / (1.0 + r), 1.0 / (1.0 + r)
        circ = MplCircle((cx, 0.0), rad, edgecolor=grid_color, fill=False, linewidth=lw_grid)
        circ.set_clip_path(clip_patch)
        ax.add_patch(circ)

    for sgn in (+1.0, -1.0):
        for x in [0.5, 1.0, 2.0]:
            yc, rad = sgn * (1.0 / x), 1.0 / abs(x)
            circ = MplCircle((1.0, yc), rad, edgecolor=grid_color, fill=False, linewidth=lw_grid)
            circ.set_clip_path(clip_patch)
            ax.add_patch(circ)

    # Linia pozioma TYLKO w obrębie okręgu Smitha (od -1 do 1), a nie przez cały rysunek
    ax.plot([-1.0, 1.0], [0.0, 0.0], color=grid_color, linewidth=lw_grid)


def generate_app_icon_png(size_px=128):
    """Zwraca gotowe bajty PNG ikony (rozmiar size_px x size_px). Rysuje w rozdzielczości
    kilkukrotnie wyższej niż docelowa i skaluje w dół filtrem LANCZOS (Pillow), żeby
    linie siatki były gładkie, ale wciąż wyraźnie widoczne nawet przy małych rozmiarach."""
    super_px = size_px * _ICON_SUPERSAMPLE

    fig = plt.figure(figsize=(super_px / _ICON_DPI, super_px / _ICON_DPI), dpi=_ICON_DPI)
    fig.patch.set_alpha(0.0)
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_facecolor("none")
    ax.set_xlim(-1.06, 1.06)
    ax.set_ylim(-1.06, 1.06)
    ax.set_aspect("equal")
    ax.axis("off")

    # scale=1.0: linewidth w punktach jest tu wyrażona względem super_px/DPI tak samo
    # jak byłaby wyrażona względem size_px na finalnym obrazku (bo linewidth w punktach
    # matplotlib nie zależy od figsize, tylko od DPI - więc wartość w punktach musi
    # odpowiadać DOCELOWEMU rozmiarowi, nie super-rozdzielczości).
    _draw_smith_icon(ax, target_px=size_px, scale=1.0)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", transparent=True)
    plt.close(fig)
    buf.seek(0)

    try:
        from PIL import Image
        img = Image.open(buf).convert("RGBA")
        img = img.resize((size_px, size_px), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()
    except Exception:
        # Awaryjnie (brak Pillow): zwróć render w natywnej (super) rozdzielczości
        # przeskalowany prostym sposobem przez samo matplotlib (figsize w calu docelowym).
        buf.seek(0)
        return buf.getvalue()


def build_ico_from_pngs(size_png_pairs):
    """Buduje plik .ico (format Windows) na podstawie listy (rozmiar, dane_png).
    Od Windows Vista plik .ico może bezpośrednio przechowywać obrazy skompresowane jako PNG,
    więc nie jest potrzebna biblioteka Pillow."""
    count = len(size_png_pairs)
    header = struct.pack("<HHH", 0, 1, count)
    entries = b""
    data_blob = b""
    offset = 6 + 16 * count
    for size, png_bytes in size_png_pairs:
        w = size if size < 256 else 0
        h = size if size < 256 else 0
        entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png_bytes), offset)
        entries += entry
        data_blob += png_bytes
        offset += len(png_bytes)
    return header + entries + data_blob


ICON_SIZES = (16, 32, 48, 64, 128, 256)
ICON_ICO_PATH = os.path.join(APP_DIR, "vna_icon.ico")
ICON_PNG_PATHS = {size: os.path.join(APP_DIR, f"vna_icon_{size}.png") for size in ICON_SIZES}


def ensure_icon_files():
    """Generuje i zapisuje na dysku pliki ikony programu (PNG w kilku rozmiarach oraz .ico
    dla Windows) - ZAWSZE na nowo przy starcie (nadpisuje ewentualne stare/nieaktualne pliki
    z poprzednich wersji), żeby zmiany w wyglądzie ikony zawsze się zastosowały.
    Zwraca słownik {rozmiar: bajty_png} do użycia bezpośrednio w pamięci (bez czytania z dysku).
    Plik vna_icon.ico można też wykorzystać jako --icon przy budowaniu .exe (np. PyInstaller)."""
    pngs = {}
    for size in ICON_SIZES:
        data = generate_app_icon_png(size)
        pngs[size] = data
        try:
            with open(ICON_PNG_PATHS[size], "wb") as f:
                f.write(data)
        except Exception:
            pass

    try:
        ico_bytes = build_ico_from_pngs([(size, pngs[size]) for size in ICON_SIZES])
        with open(ICON_ICO_PATH, "wb") as f:
            f.write(ico_bytes)
    except Exception:
        pass

    return pngs


def apply_app_icon(root_window):
    """Ustawia ikonę programu (okno + pasek zadań) zamiast domyślnej ikony Tkintera.
    Obrazy PNG są brane wprost z pamięci (nie z plików na dysku), żeby ikona zawsze
    była aktualna, nawet jeśli zapis na dysk się nie uda (np. brak uprawnień)."""
    pngs = ensure_icon_files()

    photo_images = []
    for size in ICON_SIZES:
        data = pngs.get(size)
        if data:
            try:
                photo_images.append(tk.PhotoImage(data=data, format="png"))
            except Exception:
                pass

    def _set_icon():
        if photo_images:
            try:
                root_window.iconphoto(True, *photo_images)
                root_window._icon_images_ref = photo_images  # referencja, by uniknąć usunięcia przez GC
            except Exception:
                pass

        if sys.platform.startswith("win") and os.path.exists(ICON_ICO_PATH):
            try:
                root_window.iconbitmap(default=ICON_ICO_PATH)
            except Exception:
                pass

    # Ustaw od razu...
    _set_icon()
    # ...i ponownie po w pełni zainicjowaniu okna (niektóre wersje Tcl/Tk na Windows
    # ignorują zmianę ikony paska zadań, jeśli zostanie ustawiona zbyt wcześnie).
    try:
        root_window.after(150, _set_icon)
    except Exception:
        pass

# --------------------------
# Funkcja pomocnicza - formatowanie częstotliwości (DOKŁADNIE 4 CYFRY ZNACZĄCE)
# --------------------------
def format_freq_dynamic(f_mhz):
    if f_mhz == 0: return "0 Hz"
    if f_mhz < 1e-3:
        val = f_mhz * 1e6
        unit = "Hz"
    elif f_mhz < 1.0:
        val = f_mhz * 1e3
        unit = "kHz"
    elif f_mhz < 1000.0:
        val = f_mhz
        unit = "MHz"
    else:
        val = f_mhz / 1000.0
        unit = "GHz"
    # Formatowanie .4g gwarantuje 4 cyfry znaczące (np. 221.2)
    return f"{val:.4g} {unit}"

# --------------------------
# Parsowanie pliku .cal
# --------------------------
def parse_cal_file(file_path):
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        lines = [line.strip() for line in f if line.strip()]
    h_idx = lines.index("sol_1") + 1
    num_points, start_freq, step_freq, *_ = lines[h_idx].split()
    num_points = int(num_points)
    start_freq = float(start_freq)
    step_freq = float(step_freq)

    def extract_complex(section):
        i = lines.index(section) + 1
        vals = []
        for k in range(num_points):
            re, im, *_ = map(float, lines[i + k].split())
            vals.append(complex(re, im))
        return np.array(vals, dtype=np.complex128)

    freqs_MHz = (start_freq + np.arange(num_points) * step_freq) / 1e6
    gamma_load = extract_complex("load1")
    gamma_open = extract_complex("open1")
    gamma_short = extract_complex("short1")

    phase_load = np.degrees(np.angle(gamma_load))
    phase_open = np.degrees(np.angle(gamma_open))
    phase_short = np.degrees(np.angle(gamma_short))
    phase_diff = phase_short - phase_open

    Z_load = Z0 * (1.0 + gamma_load) / (1.0 - gamma_load)
    Zload_Re = np.real(Z_load)
    Zload_Im = np.imag(Z_load)
    Zload_Abs = np.abs(Z_load)

    return {
        "freqs_MHz": freqs_MHz,
        "phase_short": phase_short,
        "phase_open": phase_open,
        "phase_load": phase_load,
        "phase_diff": phase_diff,
        "Zload_Re": Zload_Re,
        "Zload_Im": Zload_Im,
        "Zload_Abs": Zload_Abs,
    }

def get_empty_cal_data():
    return {
        "freqs_MHz": np.array([]),
        "phase_short": np.array([]),
        "phase_open": np.array([]),
        "phase_load": np.array([]),
        "phase_diff": np.array([]),
        "Zload_Re": np.array([]),
        "Zload_Im": np.array([]),
        "Zload_Abs": np.array([]),
    }

def build_series_from_data(d):
    return [
        (d["phase_short"], "Faza Short", None),
        (d["phase_open"], "Faza Open", None),
        (d["phase_load"], "Faza Load", None),
        (d["phase_diff"], "Różnica Short-Open", None),
        (d["Zload_Re"], "Re{Z_load} [Ohm]", None),
        (d["Zload_Im"], "Im{Z_load} [Ohm]", None),
        (d["Zload_Abs"], "|Z_load| [Ohm]", None),
    ]

# --------------------------
# Parsowanie plików Touchstone (S1P / S2P)
# --------------------------
def parse_touchstone_s1p(file_path):
    freq_scale = 1.0
    data_format = "MA"
    Zref = 50.0

    lines = []
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            s = raw.strip()
            if not s or s.startswith("!"):
                continue
            if "!" in s:
                s = s.split("!")[0].strip()
                if not s: continue
            
            if s.startswith("#"):
                tokens = s[1:].strip().split()
                tokens_cf = [t.upper() for t in tokens]
                if "HZ" in tokens_cf: freq_scale = 1.0
                elif "KHZ" in tokens_cf: freq_scale = 1e3
                elif "MHZ" in tokens_cf: freq_scale = 1e6
                elif "GHZ" in tokens_cf: freq_scale = 1e9
                if "RI" in tokens_cf: data_format = "RI"
                elif "DB" in tokens_cf: data_format = "DB"
                elif "MA" in tokens_cf: data_format = "MA"
                if "R" in tokens_cf:
                    try:
                        idx = tokens_cf.index("R")
                        Zref = float(tokens[idx + 1])
                    except Exception:
                        Zref = 50.0
                continue
            lines.append(s)

    f_list = []
    gamma_list = []

    for s in lines:
        parts = s.replace(",", " ").split()
        if len(parts) < 3:
            continue
        try:
            f_val = float(parts[0])
            a = float(parts[1])
            b = float(parts[2])
        except ValueError:
            continue

        if data_format == "RI":
            gamma = complex(a, b)
        elif data_format == "DB":
            mag = 10.0 ** (a / 20.0)
            ang_rad = np.deg2rad(b)
            gamma = mag * np.exp(1j * ang_rad)
        else:
            mag = a
            ang_rad = np.deg2rad(b)
            gamma = mag * np.exp(1j * ang_rad)

        f_list.append(f_val)
        gamma_list.append(gamma)

    if not f_list:
        return {"freq_MHz": np.array([]), "gamma": np.array([]), "S11": np.array([]), "Zref": Zref, "Z": np.array([])}

    freq_Hz = np.array(f_list, dtype=float) * freq_scale
    freq_MHz = freq_Hz / 1e6
    gamma = np.array(gamma_list, dtype=np.complex128)
    
    denom = 1.0 - gamma
    denom[denom == 0] = 1e-12 + 1e-12j
    Z_array = Zref * (1.0 + gamma) / denom

    return {"freq_MHz": freq_MHz, "gamma": gamma, "S11": gamma, "Zref": Zref, "Z": Z_array}

def parse_touchstone_s2p(file_path):
    freq_scale = 1e6
    data_format = "MA"
    Zref = 50.0

    lines = []
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            s = raw.strip()
            if not s or s.startswith("!"): 
                continue
            if "!" in s:
                s = s.split("!")[0].strip()
                if not s: continue
                
            if s.startswith("#"):
                tokens = [t.upper() for t in s[1:].strip().split()]
                if "HZ" in tokens: freq_scale = 1.0
                elif "KHZ" in tokens: freq_scale = 1e3
                elif "MHZ" in tokens: freq_scale = 1e6
                elif "GHZ" in tokens: freq_scale = 1e9
                
                if "RI" in tokens: data_format = "RI"
                elif "DB" in tokens: data_format = "DB"
                elif "MA" in tokens: data_format = "MA"
                
                if "R" in tokens:
                    try:
                        idx = tokens.index("R")
                        Zref = float(tokens[idx + 1])
                    except Exception:
                        Zref = 50.0
                continue
            lines.append(s)

    all_tokens = []
    for s in lines:
        all_tokens.extend(s.replace(",", " ").split())

    f_list, s11_list, s21_list, s12_list, s22_list = [], [], [], [], []

    def make_complex(a, b, fmt):
        if fmt == "RI": return complex(a, b)
        elif fmt == "DB": return (10.0 ** (a / 20.0)) * np.exp(1j * np.deg2rad(b))
        else: return a * np.exp(1j * np.deg2rad(b))

    for i in range(0, len(all_tokens) - 8, 9):
        try:
            f_val = float(all_tokens[i])
            a1, b1 = float(all_tokens[i+1]), float(all_tokens[i+2])
            a2, b2 = float(all_tokens[i+3]), float(all_tokens[i+4])
            a3, b3 = float(all_tokens[i+5]), float(all_tokens[i+6])
            a4, b4 = float(all_tokens[i+7]), float(all_tokens[i+8])
        except ValueError:
            continue

        f_list.append(f_val)
        s11_list.append(make_complex(a1, b1, data_format))
        s21_list.append(make_complex(a2, b2, data_format))
        s12_list.append(make_complex(a3, b3, data_format))
        s22_list.append(make_complex(a4, b4, data_format))

    freq_MHz = (np.array(f_list, dtype=float) * freq_scale) / 1e6
    return {
        "freq_MHz": freq_MHz,
        "S11": np.array(s11_list, dtype=np.complex128),
        "S21": np.array(s21_list, dtype=np.complex128),
        "S12": np.array(s12_list, dtype=np.complex128),
        "S22": np.array(s22_list, dtype=np.complex128),
        "Zref": Zref
    }

def parse_touchstone_s2p_s21(file_path):
    d = parse_touchstone_s2p(file_path)
    return d["freq_MHz"], np.abs(d["S21"])

plt.rcParams.update({
    'font.size': 12,
    'axes.titlesize': 14,
    'axes.labelsize': 12,
    'xtick.labelsize': 10,
    'ytick.labelsize': 10,
    'legend.fontsize': 10
})
plt.style.use("seaborn-v0_8-darkgrid")

class ToolbarCustom(NavigationToolbar2Tk):
    toolitems = [
        ('Home', 'Resetuj widok', 'home', 'home'),
        ('Back', 'Wstecz', 'back', 'back'),
        ('Forward', 'Dalej', 'forward', 'forward'),
        ('Zoom', 'Zoom', 'zoom_to_rect', 'zoom'),
        ('Save', 'Zapisz wykres', 'filesave', 'save_figure'),
    ]

    def __init__(self, canvas, window, output_path, on_load_file):
        self._output_path = output_path
        self._on_load_file = on_load_file
        super().__init__(canvas, window)
        self.btn_load = tk.Button(
            self, text="Wczytaj plik", font=("Arial", 12),
            command=self.load_new_file
        )
        self.btn_load.pack(side="left", padx=6)

    def save_figure(self, *args, **kwargs):
        try:
            self.canvas.figure.savefig(
                self._output_path, dpi=300,
                bbox_inches='tight', pad_inches=0.1
            )
            messagebox.showinfo("Zapis", f"Wykres zapisano:\n{self._output_path}")
        except Exception as e:
            messagebox.showerror("Błąd zapisu", f"Nie udało się zapisać wykresu:\n{e}")

    def set_output_path(self, path):
        self._output_path = path

    def load_new_file(self):
        new_file = filedialog.askopenfilename(
            title="Wybierz plik kalibracyjny (.cal lub .txt)",
            filetypes=[("Pliki kalibracyjne", "*.cal *.txt"), ("Wszystkie pliki", "*.*")]
        )
        if new_file:
            self._on_load_file(new_file)

class ToolbarSaveOnly(NavigationToolbar2Tk):
    toolitems = [
        ('Save', 'Zapisz wykres', 'filesave', 'save_figure'),
    ]

# --- Zakładka 1: Analiza Kalibracji ---
class PlotTab:
    def __init__(self, parent_notebook, x_array, series_list,
                 title, x_label, y_label, save_path, extra_hlines=None, on_load_file=None):
        self.frame = ttk.Frame(parent_notebook)
        parent_notebook.add(self.frame, text="Analiza wzorców kalibracyjnych")

        self.x = np.asarray(x_array, dtype=float)
        self.series = series_list
        self.extra_hlines = list(extra_hlines or [])
        self.save_path = save_path
        self.legend = None

        left = ttk.Frame(self.frame)
        left.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(0, weight=1)

        self.fig, self.ax = plt.subplots(figsize=(18, 6))
        colors = plt.rcParams['axes.prop_cycle'].by_key().get('color')
        self.lines = []
        for i, (y, lab, col) in enumerate(self.series):
            color = col if col else colors[i % len(colors)]
            line, = self.ax.plot(self.x, y, label=lab, color=color, linewidth=2)
            self.lines.append(line)

        self.hlines = []
        for yconst in self.extra_hlines:
            hline, = self.ax.plot(
                self.x if len(self.x) > 0 else [0, 1], 
                np.full_like(self.x if len(self.x) > 0 else [0, 1], yconst),
                linestyle="--", color="red", alpha=0.7, label=f"{yconst:.0f}°"
            )
            self.hlines.append(hline)

        self.ax.set_title(title, fontsize=16)
        self.ax.set_xlabel(x_label, fontsize=14)
        self.ax.set_ylabel(y_label, fontsize=14)

        handles, labels = self.ax.get_legend_handles_labels()
        ncols = max(1, len(labels))
        self.legend = self.fig.legend(
            handles, labels, loc="lower center", ncol=ncols,
            mode="expand", frameon=True, fontsize=12,
            borderpad=0.3, columnspacing=1.1
        )
        self.fig.subplots_adjust(bottom=0.17)

        start_x = self.x[0] if len(self.x) > 0 else 0.0
        end_x = self.x[-1] if len(self.x) > 0 else 1.0

        self.annotation = self.ax.annotate(
            "", xy=(start_x, 0), xytext=(15, 0),
            textcoords="offset points", ha="left", va="center",
            fontsize=12, bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="gray", alpha=0.9)
        )
        self.cursor_line = self.ax.axvline(start_x, color="k", linestyle="--", alpha=0.6)

        self.markers = []
        for line in self.lines:
            y_data = line.get_ydata()
            y0 = y_data[0] if len(y_data) > 0 else 0
            m, = self.ax.plot([start_x], [y0], marker="o", markersize=8, color=line.get_color())
            self.markers.append(m)

        self.canvas = FigureCanvasTkAgg(self.fig, master=left)
        self.canvas_widget = self.canvas.get_tk_widget()
        self.toolbar = ToolbarCustom(
            self.canvas, left, output_path=self.save_path, on_load_file=on_load_file
        )
        self.toolbar.update()
        self.toolbar.pack(side="top", fill="x")
        self.canvas_widget.pack(side="top", fill="both", expand=True)

        span = max(end_x - start_x, 1e-9)
        res = max(span / 2000.0, 1e-9)
        self.scale = tk.Scale(
            left, from_=float(start_x), to=float(end_x),
            resolution=res, orient="horizontal",
            showvalue=False, command=self.on_scale, length=1000, font=("Arial", 12)
        )
        self.scale.pack(side="top", fill="x", pady=4)

        self.value_label = ttk.Label(left, text="", font=("Arial", 12))
        self.value_label.pack(side="top", anchor="w", padx=4)

        self.check_frame = ttk.LabelFrame(left, text="Wyświetlane serie")
        self.check_frame.pack(side="top", fill="x", pady=4)
        self.check_vars = []
        for i, line in enumerate(self.lines):
            var = tk.BooleanVar(value=True)
            chk = tk.Checkbutton(
                self.check_frame, text=line.get_label(), variable=var,
                command=lambda idx=i, v=var: self.toggle_line(idx, v.get()), font=("Arial", 12)
            )
            chk.pack(side="left", padx=8, pady=2)
            self.check_vars.append(var)

        if len(self.x) > 0:
            self.ax.set_xlim(self.x[0], self.x[-1])
            mid_idx = len(self.x) // 2
            self.scale.set(self.x[mid_idx])
            self.update_cursor(float(self.scale.get()))
        else:
            self.annotation.set_visible(False)

    def on_scale(self, val):
        self.update_cursor(float(val))

    def update_cursor(self, freq):
        if len(self.x) == 0: return
        self.annotation.set_visible(True)
        idx = int(np.searchsorted(self.x, freq))
        idx = max(0, min(idx, len(self.x) - 1))
        x_sel = float(self.x[idx])
        self.value_label.config(text=f"{x_sel:.3f} MHz")
        self.cursor_line.set_xdata([x_sel, x_sel])

        visible_values = []
        for line in self.lines:
            if line.get_visible() and len(line.get_ydata()) > idx:
                visible_values.append(float(line.get_ydata()[idx]))

        y_anchor = float(np.median(visible_values)) if visible_values else 0.0

        text_lines = [f"Częstotliwość: {x_sel:.3f} MHz"]
        for line, marker in zip(self.lines, self.markers):
            if line.get_visible() and len(line.get_ydata()) > idx:
                val = float(line.get_ydata()[idx])
                marker.set_data([x_sel], [val])
                marker.set_visible(True)
                text_lines.append(f"{line.get_label()}: {val:.6f}")
            else:
                marker.set_visible(False)

        xlim = self.ax.get_xlim()
        mid_x = (xlim[0] + xlim[1]) / 2.0
        if x_sel > mid_x:
            self.annotation.set_ha("right")
            self.annotation.xytext = (-15, 0)
        else:
            self.annotation.set_ha("left")
            self.annotation.xytext = (15, 0)

        self.annotation.xy = (x_sel, y_anchor)
        self.annotation.set_text("\n".join(text_lines))
        self.canvas.draw_idle()

    def toggle_line(self, idx, visible):
        self.lines[idx].set_visible(visible)
        self.markers[idx].set_visible(visible)
        self.rebuild_legend()

    def rebuild_legend(self):
        if self.legend: self.legend.remove()
        handles = [line for line in self.lines + self.hlines if line.get_visible()]
        labels = [line.get_label() for line in handles]
        ncols = max(1, len(labels))
        self.legend = self.fig.legend(
            handles, labels, loc="lower center", ncol=ncols,
            mode="expand", frameon=True, fontsize=12,
            borderpad=0.3, columnspacing=1.1
        )
        self.fig.subplots_adjust(bottom=0.17)
        self.canvas.draw_idle()

    def update_data(self, x_array, series_list, save_path):
        self.x = np.asarray(x_array, dtype=float)
        self.series = series_list
        self.save_path = save_path
        self.toolbar.set_output_path(self.save_path)

        if len(self.x) == 0: return

        for line, (y, lab, _) in zip(self.lines, self.series):
            line.set_xdata(self.x)
            line.set_ydata(y)
            line.set_label(lab)

        for hline, yconst in zip(self.hlines, self.extra_hlines):
            hline.set_xdata(self.x)
            hline.set_ydata(np.full_like(self.x, yconst))

        self.ax.relim()
        self.ax.autoscale_view()
        self.ax.set_xlim(self.x[0], self.x[-1])

        y_min, y_max = self.ax.get_ylim()
        self.ax.set_ylim(min(y_min, -185), max(y_max, 185))
        
        current_yticks = self.ax.get_yticks()
        filtered_ticks = [t for t in current_yticks if abs(t - 180) > 15 and abs(t + 180) > 15]
        new_yticks = sorted(filtered_ticks + [-180.0, 180.0])
        self.ax.set_yticks(new_yticks)

        span = max(self.x[-1] - self.x[0], 1e-9)
        res = max(span / 2000.0, 1e-9)
        self.scale.config(from_=float(self.x[0]), to=float(self.x[-1]), resolution=res)
        mid_idx = len(self.x) // 2
        self.scale.set(self.x[mid_idx])

        self.rebuild_legend()
        self.update_cursor(float(self.scale.get()))
        self.canvas.draw_idle()


# --- Zakładka 2: Wykres Smitha ---
class SmithTab:
    def __init__(self, parent_notebook):
        self.frame = ttk.Frame(parent_notebook)
        parent_notebook.add(self.frame, text="Wykres Smitha")

        top = ttk.Frame(self.frame)
        top.pack(fill="x", padx=12, pady=(8, 4))

        self.btn_load = ttk.Button(top, text="Dodaj plik S1P", command=self.load_s1p)
        self.btn_load.pack(side="left", padx=4)

        self.btn_avg = ttk.Button(top, text="Oblicz średnią", command=self._recalc_average)
        self.btn_avg.pack(side="left", padx=4)
        
        self.btn_export = ttk.Button(top, text="Eksportuj średnią S1P", command=self.export_avg_s1p, state=tk.DISABLED)
        self.btn_export.pack(side="left", padx=4)
        
        self.btn_clear = ttk.Button(top, text="Wyczyść wykresy", command=self.clear_plots)
        self.btn_clear.pack(side="left", padx=4)

        self.check_frame = ttk.LabelFrame(self.frame, text="Wyświetlane wykresy")
        self.check_frame.pack(fill="x", padx=12, pady=4)

        fig, ax = plt.subplots(figsize=(7, 7))
        self.fig = fig
        self.ax = ax
        self.datasets = []
        self.avg_dataset = None  
        self.colors = plt.rcParams['axes.prop_cycle'].by_key().get('color')
        self.palette = [c for c in self.colors if c != "black"]

        self._setup_smith_axes()
        self._rebuild_checkboxes()

        self.canvas = FigureCanvasTkAgg(self.fig, master=self.frame)
        self.canvas_widget = self.canvas.get_tk_widget()
        self.canvas_widget.pack(fill="both", expand=True, padx=12, pady=(0, 4))

        self.scale = tk.Scale(self.frame, from_=0, to=1000, orient="horizontal", showvalue=False, command=self.on_scale, font=("Arial", 12))
        self.scale.pack(side="bottom", fill="x", padx=12, pady=(4, 12))
        
        self.slider_pts = []
        self.annot = None

    def _setup_smith_axes(self):
        ax = self.ax
        ax.clear()

        boundary = MplCircle((0.0, 0.0), 1.0, edgecolor="lightgray", fill=False, linewidth=1.5)
        ax.add_patch(boundary)

        ax.axhline(0.0, color="lightgray", linewidth=1.0)
        ax.axvline(0.0, color="lightgray", linewidth=1.0)

        ax.set_aspect("equal", adjustable="box")
        ax.set_xlim(-1.1, 1.1)
        ax.set_ylim(-1.1, 1.1)
        ax.set_xlabel("Real")
        ax.set_ylabel("Img")
        ax.set_title("Wykres Smitha")

        self._draw_smith_grid(ax)
        self.fig.tight_layout()

    def _draw_smith_grid(self, ax):
        clip_patch = MplCircle((0.0, 0.0), 1.0, transform=ax.transData)
        grid_color, lw, alpha = "#c9c9c9", 0.6, 0.7

        for r in [0.2, 0.5, 1.0, 2.0, 5.0]:
            cx, rad = r / (1.0 + r), 1.0 / (1.0 + r)
            circ = MplCircle((cx, 0.0), rad, edgecolor=grid_color, fill=False, linewidth=lw, alpha=alpha)
            circ.set_clip_path(clip_patch)
            ax.add_patch(circ)

        for sgn in (+1.0, -1.0):
            for x in [0.2, 0.5, 1.0, 2.0, 5.0]:
                yc, rad = sgn * (1.0 / x), 1.0 / abs(x)
                circ = MplCircle((1.0, yc), rad, edgecolor=grid_color, fill=False, linewidth=lw, alpha=alpha)
                circ.set_clip_path(clip_patch)
                ax.add_patch(circ)

    def _rebuild_checkboxes(self):
        for widget in self.check_frame.winfo_children():
            widget.destroy()

        if not self.datasets:
            ttk.Label(self.check_frame, text="Brak wczytanych plików", font=("Arial", 10, "italic")).pack(side="left", padx=5, pady=2)
            return

        for d in self.datasets:
            if "visible_var" not in d:
                d["visible_var"] = tk.BooleanVar(value=True)
            
            font_style = ("Arial", 10, "bold") if d.get("is_avg") else ("Arial", 10)
            
            chk = tk.Checkbutton(
                self.check_frame, 
                text=d["name"], 
                variable=d["visible_var"],
                command=self.redraw_all,
                font=font_style
            )
            chk.pack(side="left", padx=8, pady=2)

    def clear_plots(self):
        self.datasets = []
        self.avg_dataset = None
        self.btn_export.config(state=tk.DISABLED)
        self._rebuild_checkboxes()
        self.redraw_all()
        if self.annot:
            try:
                self.annot.remove()
            except ValueError:
                pass
            self.annot = None
            self.canvas.draw_idle()

    def redraw_all(self):
        self._setup_smith_axes()
        self.slider_pts = []
        
        # Tworzenie dynamicznego dymka z dodatkową linią wskazującą (arrowprops)
        self.annot = self.ax.annotate(
            "", xy=(0,0), xytext=(30, 30), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.5", fc="lightyellow", ec="gray", alpha=0.95),
            arrowprops=dict(arrowstyle="-", color="gray", alpha=0.7),
            fontsize=9, zorder=20
        )
        self.annot.set_visible(False)

        visible_count = 0
        min_f, max_f = float('inf'), float('-inf')

        for i, d in enumerate(self.datasets):
            if not d.get("visible_var", tk.BooleanVar(value=True)).get():
                continue
                
            visible_count += 1
            if len(d["freq_MHz"]) > 0:
                min_f = min(min_f, d["freq_MHz"][0])
                max_f = max(max_f, d["freq_MHz"][-1])

            is_avg = d.get("is_avg", False)
            if is_avg:
                c, lw, alpha, z_order = "black", 2.5, 1.0, 5
            else:
                c = self.palette[i % len(self.palette)]
                lw, alpha, z_order = 1.0, 0.7, 2

            self.ax.plot(np.real(d["gamma"]), np.imag(d["gamma"]),
                         color=c, linewidth=lw, marker="o", markersize=3, 
                         alpha=alpha, label=d["name"], zorder=z_order)

        if visible_count > 0:
            self.ax.legend(loc="upper right", fontsize=10)
            
        if min_f != float('inf') and max_f != float('-inf'):
            span = max_f - min_f
            res = max(round(span / 1000.0, 6), 0.001)
            self.scale.config(from_=min_f, to=max_f, resolution=res)
            self.on_scale(self.scale.get())

        self.canvas.draw_idle()

    def _recalc_average(self):
        source_datasets = [d for d in self.datasets if not d.get("is_avg")]
        
        if not source_datasets:
            self.avg_dataset = None
            self.btn_export.config(state=tk.DISABLED)
            self.datasets = []
            self._rebuild_checkboxes()
            self.redraw_all()
            return

        if len(source_datasets) < 2:
            messagebox.showinfo("Informacja", "Potrzeba co najmniej 2 wczytanych plików do wyliczenia średniej.")
            return

        base_freq = source_datasets[0]["freq_MHz"]
        base_zref = source_datasets[0].get("Zref", 50.0)

        for d in source_datasets[1:]:
            if len(d["freq_MHz"]) != len(base_freq) or not np.allclose(d["freq_MHz"], base_freq, atol=1e-5):
                messagebox.showwarning(
                    "Niezgodność osi częstotliwości", 
                    f"Plik '{d['name']}' ma inną oś częstotliwości niż pierwszy plik.\nUśrednianie może dać błędne wyniki!"
                )

        gamma_sum = np.zeros_like(source_datasets[0]["gamma"], dtype=np.complex128)
        valid_count = 0
        
        for d in source_datasets:
            g = d["gamma"]
            min_len = min(len(gamma_sum), len(g))
            gamma_sum = gamma_sum[:min_len]
            g = g[:min_len]
            gamma_sum += g
            valid_count += 1

        avg_gamma = gamma_sum / valid_count
        base_freq = base_freq[:len(avg_gamma)]

        denom = (1.0 - avg_gamma)
        denom[np.isclose(denom, 0.0)] = np.nan
        avg_Z = base_zref * (1.0 + avg_gamma) / denom

        d_avg = {
            "freq_MHz": base_freq, "gamma": avg_gamma, "Z": avg_Z,
            "Zref": base_zref, "name": f"Średnia ({valid_count} pliki)",
            "is_avg": True,
            "visible_var": tk.BooleanVar(value=True)
        }

        self.avg_dataset = d_avg
        self.btn_export.config(state=tk.NORMAL)
        
        self.datasets = source_datasets + [d_avg]
        self._rebuild_checkboxes()
        self.redraw_all()

    def load_s1p(self):
        source_datasets = [d for d in self.datasets if not d.get("is_avg")]
        if len(source_datasets) >= 5:
            messagebox.showwarning("Limit", "Osiągnięto limit 5 wykresów źródłowych. Użyj przycisku 'Wyczyść wykresy'.")
            return
        
        path = filedialog.askopenfilename(title="Wybierz plik .s1p", filetypes=[("Touchstone S1P", "*.s1p *.S1P")])
        if not path: return
        try:
            d = parse_touchstone_s1p(path)
            d["name"] = os.path.basename(path)
            d["visible_var"] = tk.BooleanVar(value=True)
            
            self.datasets.append(d)
            self._rebuild_checkboxes()
            self.redraw_all()
        except Exception as e:
            messagebox.showerror("Błąd", f"Błąd wczytania: {e}")

    def export_avg_s1p(self):
        if not self.avg_dataset:
            return
            
        save_path = filedialog.asksaveasfilename(
            title="Zapisz uśredniony plik S1P",
            defaultextension=".s1p",
            filetypes=[("Touchstone S1P", "*.s1p"), ("Wszystkie pliki", "*.*")],
            initialfile="usredniony.s1p"
        )
        
        if not save_path:
            return
            
        try:
            with open(save_path, "w", encoding="utf-8") as f:
                f.write("! Plik S1P wygenerowany - Uśrednione pomiary\n")
                zref = self.avg_dataset.get("Zref", 50.0)
                f.write(f"# MHz S RI {zref}\n")
                
                freqs = self.avg_dataset["freq_MHz"]
                gammas = self.avg_dataset["gamma"]
                
                for freq, gamma in zip(freqs, gammas):
                    f.write(f"{freq:.6f} {np.real(gamma):.6f} {np.imag(gamma):.6f}\n")
                    
            messagebox.showinfo("Sukces", f"Pomyślnie zapisano uśredniony plik do:\n{save_path}")
        except Exception as e:
            messagebox.showerror("Błąd", f"Wystąpił błąd podczas zapisu pliku:\n{e}")

    def on_scale(self, val):
        if not self.datasets: return
        target_f = float(val)

        for pt in self.slider_pts:
            pt.remove()
        self.slider_pts = []
        
        texts = [f"F = {target_f:.3f} MHz"]
        
        anchor_x, anchor_y = 0.0, 0.0
        found_anchor = False

        for idx, d in enumerate(self.datasets):
            if not d.get("visible_var", tk.BooleanVar(value=True)).get(): continue
            if d["gamma"].size == 0: continue
            
            f_arr = d["freq_MHz"]
            
            # Płynna interpolacja Gamma
            gamma_real = np.interp(target_f, f_arr, np.real(d["gamma"]))
            gamma_imag = np.interp(target_f, f_arr, np.imag(d["gamma"]))
            gamma = gamma_real + 1j * gamma_imag
            
            zref = d.get("Zref", 50.0)
            denom = 1.0 - gamma
            if denom == 0: denom = 1e-12 + 1e-12j
            z = zref * (1.0 + gamma) / denom
            
            if not found_anchor:
                anchor_x = gamma_real
                anchor_y = gamma_imag
                found_anchor = True
            
            c = "black" if d.get("is_avg") else self.palette[idx % len(self.palette)]
            pt, = self.ax.plot([gamma_real], [gamma_imag], 'o', markersize=7, color=c, markeredgecolor='white', zorder=10)
            self.slider_pts.append(pt)
            
            z_real = np.real(z)
            z_imag = np.imag(z)
            sign = "+" if z_imag >= 0 else ""
            texts.append(f"{d['name']}: Z = {z_real:.1f}{sign}{z_imag:.1f}j Ohm")

        if found_anchor and self.annot:
            readout_str = "\n".join(texts)
            self.annot.set_text(readout_str)
            self.annot.xy = (anchor_x, anchor_y)
            
            # Dynamiczne odsuwanie ramki z zachowaniem marginesu bezpieczenstwa (30 punktów przestrzeni)
            halign = 'right' if anchor_x > 0 else 'left'
            valign = 'top' if anchor_y > 0 else 'bottom'
            x_off = -30 if anchor_x > 0 else 30
            y_off = -30 if anchor_y > 0 else 30
            
            self.annot.set_ha(halign)
            self.annot.set_va(valign)
            self.annot.xytext = (x_off, y_off)
            self.annot.set_visible(True)

        self.canvas.draw_idle()

# --- Zakładka 3: Analizator plików Touchstone ---
class TouchstoneAnalyzerTab:
    def __init__(self, parent_notebook):
        self.frame = ttk.Frame(parent_notebook)
        parent_notebook.add(self.frame, text="Analizator Touchstone")

        self.networks = {i: None for i in range(4)}
        self.filenames = {i: "Brak pliku" for i in range(4)}
        self.visibility_vars = {i: tk.BooleanVar(value=True) for i in range(4)}
        
        self.data_type = tk.StringVar(value="S")
        self.plot_format = tk.StringVar(value="Moduł")
        
        self.port_vars = {
            "11": tk.BooleanVar(value=True),
            "21": tk.BooleanVar(value=False),
            "12": tk.BooleanVar(value=False),
            "22": tk.BooleanVar(value=False)
        }
        
        self.filter_passive = tk.BooleanVar(value=False)
        self.plotted_lines = []
        self.current_freq_unit = "GHz"

        self._create_ui()

    def _create_ui(self):
        control_frame = ttk.Frame(self.frame, padding=10, width=300)
        control_frame.pack(side=tk.LEFT, fill=tk.Y)

        ttk.Label(control_frame, text="Wczytywanie plików", font=("Helvetica", 11, "bold")).pack(pady=(0, 10))

        self.file_labels = []
        for i in range(4):
            frame = ttk.Frame(control_frame)
            frame.pack(fill=tk.X, pady=5)

            btn = ttk.Button(frame, text=f"Wczytaj Plik {i+1}", width=12, command=lambda idx=i: self.load_file(idx))
            btn.pack(side=tk.LEFT, padx=5)

            chk = ttk.Checkbutton(frame, variable=self.visibility_vars[i], command=self.update_plot)
            chk.pack(side=tk.LEFT)

            lbl = ttk.Label(frame, text=self.filenames[i], width=18, anchor="w")
            lbl.pack(side=tk.LEFT, padx=5)
            self.file_labels.append(lbl)

        ttk.Separator(control_frame, orient='horizontal').pack(fill=tk.X, pady=10)

        ttk.Label(control_frame, text="1. Analizowana wartość", font=("Helvetica", 10, "bold")).pack(pady=5)
        for dt in ["S", "Z (Impedancja)", "VSWR"]:
            ttk.Radiobutton(control_frame, text=dt, variable=self.data_type, value=dt, command=self.update_plot).pack(anchor=tk.W, pady=2)

        ttk.Separator(control_frame, orient='horizontal').pack(fill=tk.X, pady=10)

        ttk.Label(control_frame, text="2. Porty", font=("Helvetica", 10, "bold")).pack(pady=5)
        ports_frame = ttk.Frame(control_frame)
        ports_frame.pack(fill=tk.X)
        for port in ["11", "21", "12", "22"]:
            ttk.Checkbutton(ports_frame, text=port, variable=self.port_vars[port], command=self.update_plot).pack(side=tk.LEFT, padx=3)

        ttk.Separator(control_frame, orient='horizontal').pack(fill=tk.X, pady=10)

        ttk.Label(control_frame, text="3. Format wykresu", font=("Helvetica", 10, "bold")).pack(pady=5)
        for fmt in ["Moduł", "Faza"]:
            ttk.Radiobutton(control_frame, text=fmt, variable=self.plot_format, value=fmt, command=self.update_plot).pack(anchor=tk.W, pady=2)

        ttk.Separator(control_frame, orient='horizontal').pack(fill=tk.X, pady=10)
        
        ttk.Label(control_frame, text="4. Filtry i Korekty", font=("Helvetica", 10, "bold")).pack(pady=5)
        ttk.Checkbutton(
            control_frame, 
            text="Wymuś pasywność (obcinaj |S| >= 1)", 
            variable=self.filter_passive, 
            command=self.update_plot
        ).pack(anchor=tk.W, pady=2)

        right_frame = ttk.Frame(self.frame)
        right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self.fig, self.ax = plt.subplots(figsize=(8, 5))
        self.canvas = FigureCanvasTkAgg(self.fig, master=right_frame)
        
        # ZMIANA: Standardowy pasek narzędzi Matplotlib (zawiera Zoom, Przesuwanie, Cofanie itp.)
        self.toolbar = NavigationToolbar2Tk(self.canvas, right_frame)
        self.toolbar.update()
        self.toolbar.pack(side="top", fill="x")
        self.canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        
        slider_panel = ttk.Frame(right_frame, padding=10)
        slider_panel.pack(side=tk.BOTTOM, fill=tk.X)
        
        ttk.Label(slider_panel, text="Przestrajanie markerów:", font=("Helvetica", 9, "bold")).pack(anchor=tk.W)
        
        self.markers_data = [
            {"val": tk.DoubleVar(), "color": "#d62728", "vline": None, "annot": None},
            {"val": tk.DoubleVar(), "color": "#1f77b4", "vline": None, "annot": None},
            {"val": tk.DoubleVar(), "color": "#2ca02c", "vline": None, "annot": None}
        ]
        
        for i, m in enumerate(self.markers_data):
            row = ttk.Frame(slider_panel)
            row.pack(fill=tk.X, pady=2)
            ttk.Label(row, text=f"M{i+1}:", foreground=m["color"], font=("Arial", 10, "bold")).pack(side=tk.LEFT, padx=5)
            scale = ttk.Scale(row, orient=tk.HORIZONTAL, variable=m["val"], command=lambda val, idx=i: self.on_slider_move(idx, val))
            scale.pack(side=tk.LEFT, fill=tk.X, expand=True)
            m["scale"] = scale

        self.update_plot()

    def load_file(self, index):
        filepath = filedialog.askopenfilename(
            title=f"Wybierz plik Touchstone do slotu {index+1}",
            filetypes=(("Pliki Touchstone", "*.s1p *.s2p"), ("Wszystkie pliki", "*.*"))
        )
        if filepath:
            try:
                ntwk = rf.Network(filepath)
                self.networks[index] = ntwk
                
                filename = os.path.basename(filepath)
                display_name = filename if len(filename) < 18 else filename[:15] + "..."
                self.filenames[index] = display_name
                self.file_labels[index].config(text=self.filenames[index])
                
                self.update_plot()
            except Exception as e:
                messagebox.showerror("Błąd", f"Nie udało się wczytać pliku.\nSzczegóły: {str(e)}")

    def update_plot(self):
        self.ax.clear()
        
        for m in self.markers_data:
            m["vline"] = None
            m["annot"] = None
            
        self.plotted_lines.clear()
        
        d_type = self.data_type.get()
        fmt = self.plot_format.get()
        plotted_anything = False
        
        self.current_freq_unit = "GHz"
        scale = 1e9
        min_freq = float('inf')
        max_freq = float('-inf')

        for i in range(4):
            if self.networks[i] is not None and self.visibility_vars[i].get():
                self.current_freq_unit = self.networks[i].frequency.unit.upper()
                if self.current_freq_unit == 'HZ': scale = 1.0
                elif self.current_freq_unit == 'KHZ': scale = 1e3
                elif self.current_freq_unit == 'MHZ': scale = 1e6
                elif self.current_freq_unit == 'GHZ': scale = 1e9
                elif self.current_freq_unit == 'THZ': scale = 1e12
                break

        for i in range(4):
            if self.networks[i] is not None and self.visibility_vars[i].get():
                ntwk = self.networks[i]
                label_name = f"P{i+1} ({ntwk.name})"
                
                freq = ntwk.frequency.f / scale
                min_freq = min(min_freq, freq.min())
                max_freq = max(max_freq, freq.max())

                for p_param, var in self.port_vars.items():
                    if var.get():
                        out_p = int(p_param[0]) - 1
                        in_p = int(p_param[1]) - 1

                        if out_p < ntwk.number_of_ports and in_p < ntwk.number_of_ports:
                            s_val = ntwk.s[:, out_p, in_p].copy()

                            if self.filter_passive.get():
                                mag = np.abs(s_val)
                                if np.any(mag >= 1.0):
                                    phase = np.angle(s_val)
                                    mag = np.clip(mag, a_min=None, a_max=0.999) 
                                    s_val = mag * np.exp(1j * phase)

                            y_val = None
                            unit = ""
                            line_label = ""

                            if d_type == "S":
                                if fmt == "Moduł":
                                    y_val = 20 * np.log10(np.abs(s_val) + 1e-12)
                                    unit = "dB"
                                    line_label = f"{label_name} Moduł S{p_param}"
                                elif fmt == "Faza":
                                    y_val = np.angle(s_val, deg=True)
                                    unit = "deg"
                                    line_label = f"{label_name} Faza S{p_param}"

                            elif d_type == "Z (Impedancja)":
                                if p_param in ["11", "22"]:
                                    z0 = np.array(ntwk.z0)
                                    z0_port = z0[:, out_p] if z0.ndim == 2 else z0
                                        
                                    denominator = 1 - s_val
                                    denominator[denominator == 0] = 1e-12 + 1e-12j
                                    z_in = z0_port * (1 + s_val) / denominator
                                    
                                    if fmt == "Moduł":
                                        y_val = np.abs(z_in)
                                        unit = "Ohm"
                                        line_label = f"{label_name} Moduł Z{p_param}"
                                    elif fmt == "Faza":
                                        y_val = np.angle(z_in, deg=True)
                                        unit = "deg"
                                        line_label = f"{label_name} Faza Z{p_param}"

                            elif d_type == "VSWR":
                                if p_param in ["11", "22"]:
                                    mag_s = np.abs(s_val)
                                    denominator = 1 - mag_s
                                    denominator[denominator == 0] = 1e-12
                                    y_val = (1 + mag_s) / denominator 
                                    unit = ""
                                    line_label = f"{label_name} VSWR{p_param}"

                            if y_val is not None:
                                self.ax.plot(freq, y_val, label=line_label)
                                self.plotted_lines.append({'name': line_label, 'x': freq, 'y': y_val, 'unit': unit})
                                plotted_anything = True

        if plotted_anything:
            self.ax.legend(loc='upper right', fontsize='small')
            self.ax.set_xlabel(f"Częstotliwość ({self.current_freq_unit})")
            
            if d_type == "VSWR":
                self.ax.set_title("Analiza współczynnika VSWR")
                self.ax.set_ylabel("VSWR")
            elif d_type == "Z (Impedancja)":
                self.ax.set_title("Analiza Impedancji Wejściowej (Zin/Zout)")
                self.ax.set_ylabel("Moduł Z [Ohm]" if fmt == "Moduł" else "Faza Z [deg]")
            elif d_type == "S":
                self.ax.set_title("Analiza Parametrów S")
                self.ax.set_ylabel("Moduł S [dB]" if fmt == "Moduł" else "Faza S [deg]")
                
            self.ax.grid(True, linestyle='--', alpha=0.6)
            
            span = max_freq - min_freq
            if span == 0: span = 1.0
            
            for i, m in enumerate(self.markers_data):
                m["scale"].config(from_=min_freq, to=max_freq)
                val = min_freq + span * (0.25 + i * 0.25)
                m["val"].set(val)
                self.on_slider_move(i, val)
        else:
            self.ax.set_title("Brak danych do wyświetlenia (Sprawdź zaznaczone porty)")
            self.ax.grid(False)
            for m in self.markers_data:
                m["scale"].config(from_=0, to=1)

        self.canvas.draw()

    def on_slider_move(self, idx, val):
        if not self.plotted_lines:
            return
            
        current_f = float(val)
        xlim = self.ax.get_xlim()
        m = self.markers_data[idx]
        
        if m["vline"] is not None and m["vline"] in self.ax.lines:
            m["vline"].set_xdata([current_f, current_f])
        else:
            m["vline"] = self.ax.axvline(x=current_f, color=m["color"], linestyle='--', alpha=0.8, linewidth=1.5)
            
        text_lines = [f"M{idx+1}: F = {current_f:.4f} {self.current_freq_unit}"]
        for line in self.plotted_lines:
            # ZMIANA: Płynna interpolacja zamiast skakania po dyskretnych punktach
            val_y = np.interp(current_f, line['x'], line['y'])
            unit_str = f" {line['unit']}" if line['unit'] else ""
            
            if abs(val_y) >= 1000:
                val_str = f"{val_y:.1f}"
            else:
                val_str = f"{val_y:.3f}"
                
            text_lines.append(f"{line['name']}: {val_str}{unit_str}")
            
        readout_str = "\n".join(text_lines)
        
        mid_point = (xlim[0] + xlim[1]) / 2
        halign = 'right' if current_f > mid_point else 'left'
        x_offset = -0.015 * (xlim[1] - xlim[0]) if current_f > mid_point else 0.015 * (xlim[1] - xlim[0])
            
        trans = self.ax.get_xaxis_transform()
        y_pos = 0.95 - (idx * 0.2)

        if m["annot"] is None or m["annot"] not in self.ax.texts:
            m["annot"] = self.ax.text(
                current_f + x_offset, y_pos, readout_str,
                transform=trans, horizontalalignment=halign, verticalalignment='top',
                bbox=dict(boxstyle="round,pad=0.5", fc="#ffffff", ec=m["color"], alpha=0.9),
                fontsize=9, zorder=10
            )
        else:
            m["annot"].set_text(readout_str)
            m["annot"].set_position((current_f + x_offset, y_pos))
            m["annot"].set_horizontalalignment(halign)

        self.canvas.draw_idle()
        

# --- Zakładka 4: Stała Dielektryczna - 2 linie ---
class DielectricConstantTab:
    def __init__(self, parent_notebook):
        self.frame = ttk.Frame(parent_notebook)
        parent_notebook.add(self.frame, text="Er - 2 linie")

        top = ttk.Frame(self.frame)
        top.pack(side="top", fill="x", padx=10, pady=10)

        ctrl_frame = ttk.Frame(top)
        ctrl_frame.pack(side="left", fill="y")

        ttk.Label(ctrl_frame, text="Wyznaczanie eps_eff z dwóch pomiarów S11 (Opóźnienie Grupowe).", font=("Arial", 10, "bold")).grid(row=0, column=0, columnspan=4, pady=(0, 10), sticky="w")

        ttk.Label(ctrl_frame, text="Linia 1 - Długość L1 [mm]:").grid(row=1, column=0, sticky="w", pady=5)
        self.var_l1 = tk.StringVar(value="50")
        ttk.Entry(ctrl_frame, textvariable=self.var_l1, width=10).grid(row=1, column=1, padx=5)
        self.btn_f1 = ttk.Button(ctrl_frame, text="Wczytaj S1P (L1)", command=self.load_f1)
        self.btn_f1.grid(row=1, column=2, padx=5)
        self.lbl_f1 = ttk.Label(ctrl_frame, text="[Brak pliku]")
        self.lbl_f1.grid(row=1, column=3, sticky="w")

        ttk.Label(ctrl_frame, text="Linia 2 - Długość L2 [mm]:").grid(row=2, column=0, sticky="w", pady=5)
        self.var_l2 = tk.StringVar(value="100")
        ttk.Entry(ctrl_frame, textvariable=self.var_l2, width=10).grid(row=2, column=1, padx=5)
        self.btn_f2 = ttk.Button(ctrl_frame, text="Wczytaj S1P (L2)", command=self.load_f2)
        self.btn_f2.grid(row=2, column=2, padx=5)
        self.lbl_f2 = ttk.Label(ctrl_frame, text="[Brak pliku]")
        self.lbl_f2.grid(row=2, column=3, sticky="w")

        ttk.Button(ctrl_frame, text="Oblicz i generuj wykres eps_eff", command=self.calculate_and_plot).grid(row=3, column=0, columnspan=2, pady=15, sticky="w")
        
        self.lbl_info = ttk.Label(ctrl_frame, text="* Kalkulacja niezależna od częstotliwości startowej (oparta na pochodnej fazy - group delay).", font=("Arial", 9))
        self.lbl_info.grid(row=4, column=0, columnspan=4, sticky="w")

        self.data1 = None
        self.data2 = None

        plot_frame = ttk.Frame(self.frame)
        plot_frame.pack(side="top", fill="both", expand=True, padx=10, pady=10)

        self.fig, self.ax = plt.subplots(figsize=(10, 5))
        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_frame)
        self.canvas_widget = self.canvas.get_tk_widget()
        
        self.toolbar = ToolbarSaveOnly(self.canvas, plot_frame)
        self.toolbar.update()
        self.toolbar.pack(side="top", fill="x")
        self.canvas_widget.pack(side="top", fill="both", expand=True)
        
        self.scale = tk.Scale(
            plot_frame, from_=0, to=1000,
            orient="horizontal", showvalue=False, command=self.on_scale, font=("Arial", 12)
        )
        self.scale.pack(side="top", fill="x", pady=4)

        self.ax.set_title("Efektywna stała dielektryczna")
        self.ax.set_xlabel("Częstotliwość [MHz]")
        self.ax.set_ylabel("eps_eff")
        
        self.ax.set_xlim(0, 1000)
        self.ax.set_ylim(1, 10)

        self.line_plot, = self.ax.plot([], [], color="tab:blue", lw=2)

        self.cursor_vline = self.ax.axvline(x=0, color="k", linestyle="--", alpha=0.6, visible=False)
        self.cursor_point, = self.ax.plot([0], [0], marker="o", color="red", visible=False)
        self.cursor_annot = self.ax.annotate(
            "", xy=(0,0), xytext=(10, 10), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="gray", alpha=0.9)
        )
        self.cursor_annot.set_visible(False)
        self.canvas.mpl_connect("motion_notify_event", self.on_hover)
        
        self.current_f = np.array([])
        self.current_eps = np.array([])

    def load_f1(self):
        path = filedialog.askopenfilename(title="Wybierz S1P dla L1", filetypes=[("S1P", "*.s1p *.S1P")])
        if path:
            self.data1 = parse_touchstone_s1p(path)
            self.lbl_f1.config(text=os.path.basename(path))

    def load_f2(self):
        path = filedialog.askopenfilename(title="Wybierz S1P dla L2", filetypes=[("S1P", "*.s1p *.S1P")])
        if path:
            self.data2 = parse_touchstone_s1p(path)
            self.lbl_f2.config(text=os.path.basename(path))

    def smooth_data(self, y, box_pts):
        if len(y) < box_pts:
            return y
        box = np.ones(box_pts) / box_pts
        y_smooth = np.convolve(y, box, mode='same')
        pad = box_pts // 2
        y_smooth[:pad] = y_smooth[pad]
        y_smooth[-pad:] = y_smooth[-pad-1]
        return y_smooth

    def calculate_and_plot(self):
        if not self.data1 or not self.data2:
            messagebox.showwarning("Brak danych", "Wczytaj oba pliki S1P przed obliczeniami.")
            return
            
        try:
            l1_m = float(self.var_l1.get().replace(",", ".")) / 1000.0
            l2_m = float(self.var_l2.get().replace(",", ".")) / 1000.0
        except ValueError:
            messagebox.showerror("Błąd", "Nieprawidłowe formaty długości L1 lub L2.")
            return

        delta_L = abs(l2_m - l1_m)
        if delta_L == 0:
            messagebox.showerror("Błąd", "Długości muszą być różne (ΔL ≠ 0).")
            return

        f1 = self.data1["freq_MHz"]
        f2 = self.data2["freq_MHz"]
        min_len = min(len(f1), len(f2))
        
        if min_len < 2: 
            return
            
        freqs = f1[:min_len]

        ph1_rad = np.unwrap(np.angle(self.data1["gamma"][:min_len]))
        ph2_rad = np.unwrap(np.angle(self.data2["gamma"][:min_len]))

        freqs_hz = freqs * 1e6
        
        dph1_df = np.gradient(ph1_rad, freqs_hz)
        dph2_df = np.gradient(ph2_rad, freqs_hz)

        tau_g1 = -dph1_df / (2.0 * np.pi)
        tau_g2 = -dph2_df / (2.0 * np.pi)

        delta_tau_g = np.abs(tau_g2 - tau_g1)
        delta_tau_g_smoothed = self.smooth_data(delta_tau_g, box_pts=5)

        eps_eff = ((C_LIGHT * delta_tau_g_smoothed) / (2.0 * delta_L)) ** 2

        self.current_f = freqs
        self.current_eps = eps_eff

        self.line_plot.set_data(self.current_f, self.current_eps)
        self.ax.relim()
        self.ax.autoscale_view()
        self.ax.set_xlim(self.current_f[0], self.current_f[-1])
        
        valid_eps = eps_eff[~np.isnan(eps_eff) & ~np.isinf(eps_eff)]
        if len(valid_eps) > 0:
            p_min, p_max = np.percentile(valid_eps, 5), np.percentile(valid_eps, 95)
            span = p_max - p_min if p_max > p_min else 1.0
            self.ax.set_ylim(max(0, p_min - span*0.5), p_max + span*0.5)
            
        span_f = self.current_f[-1] - self.current_f[0]
        res = max(span_f / 2000.0, 1e-6)
        self.scale.config(from_=self.current_f[0], to=self.current_f[-1], resolution=res)
        
        mid_f = float(self.current_f[len(self.current_f) // 2])
        self.scale.set(mid_f)
        self.update_cursor(mid_f)

        self.canvas.draw()

    def on_scale(self, val):
        if len(self.current_f) == 0: return
        self.update_cursor(float(val))

    def update_cursor(self, target_f):
        if len(self.current_f) == 0: return
        
        idx = int(np.searchsorted(self.current_f, target_f))
        idx = max(0, min(idx, len(self.current_f) - 1))
        
        xf = self.current_f[idx]
        ye = self.current_eps[idx]

        self.cursor_vline.set_xdata([xf, xf])
        self.cursor_vline.set_visible(True)
        self.cursor_point.set_data([xf], [ye])
        self.cursor_point.set_visible(True)
        
        xlim = self.ax.get_xlim()
        mid_point = (xlim[0] + xlim[1]) / 2.0
        
        if xf > mid_point:
            halign = 'right'
            x_offset = -10
        else:
            halign = 'left'
            x_offset = 10
            
        self.cursor_annot.xy = (xf, ye)
        
        freq_str = format_freq_dynamic(xf)
        self.cursor_annot.set_text(f"f = {freq_str}\neps_eff = {ye:.4g}")
        self.cursor_annot.set_ha(halign)
        self.cursor_annot.xytext = (x_offset, 10)
        self.cursor_annot.set_visible(True)
        
        self.canvas.draw_idle()

    def on_hover(self, event):
        if event.inaxes is not self.ax or len(self.current_f) == 0:
            self.cursor_vline.set_visible(False)
            self.cursor_point.set_visible(False)
            self.cursor_annot.set_visible(False)
            self.canvas.draw_idle()
            return
        self.scale.set(event.xdata)


# --- Zakładka 5: Rezonator Pierścieniowy ---
class QTab:
    def __init__(self, parent_notebook):
        self.frame = ttk.Frame(parent_notebook)
        parent_notebook.add(self.frame, text="Er - rezonator")

        top_container = ttk.Frame(self.frame)
        top_container.pack(fill="x", padx=10, pady=5)

        # 1. Parametry Geometrii
        lf_geom = ttk.LabelFrame(top_container, text="1. Parametry Geometrii i Modów")
        lf_geom.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)

        ttk.Label(lf_geom, text="Średnica d [mm]:").grid(row=0, column=0, sticky="w", pady=5, padx=5)
        self.var_d = tk.StringVar(value="30.0")
        ttk.Entry(lf_geom, textvariable=self.var_d, font=("Arial", 11), width=10).grid(row=0, column=1, pady=5, padx=5)

        ttk.Label(lf_geom, text="Szerokość ścieżki w [mm]:").grid(row=1, column=0, sticky="w", pady=5, padx=5)
        self.var_w = tk.StringVar(value="2.0")
        ttk.Entry(lf_geom, textvariable=self.var_w, font=("Arial", 11), width=10).grid(row=1, column=1, pady=5, padx=5)

        ttk.Label(lf_geom, text="Grubość laminatu h [mm]:").grid(row=2, column=0, sticky="w", pady=5, padx=5)
        self.var_h = tk.StringVar(value="1.5")
        ttk.Entry(lf_geom, textvariable=self.var_h, font=("Arial", 11), width=10).grid(row=2, column=1, pady=5, padx=5)

        ttk.Label(lf_geom, text="Numer modu (n):").grid(row=3, column=0, sticky="w", pady=5, padx=5)
        self.var_n_start = tk.StringVar(value="1")
        ttk.Entry(lf_geom, textvariable=self.var_n_start, font=("Arial", 11), width=10).grid(row=3, column=1, pady=5, padx=5)

        self.var_d.trace_add("write", lambda *args: self.calculate_and_update_table())
        self.var_w.trace_add("write", lambda *args: self.calculate_and_update_table())
        self.var_h.trace_add("write", lambda *args: self.calculate_and_update_table())
        self.var_n_start.trace_add("write", lambda *args: self.calculate_and_update_table())

        # 2. Pre-Test Szczeliny
        lf_pretest = ttk.LabelFrame(top_container, text="2. Pre-Test: Ocena sprzężenia")
        lf_pretest.grid(row=0, column=1, sticky="nsew", padx=5, pady=5)

        ttk.Label(lf_pretest, text="Dopuszczalny błąd Qu (%):").grid(row=0, column=0, sticky="w", pady=5, padx=5)
        self.var_pre_err_q = tk.StringVar(value="5")
        ttk.Entry(lf_pretest, textvariable=self.var_pre_err_q, font=("Arial", 11), width=8).grid(row=0, column=1, pady=5, padx=5)

        ttk.Button(lf_pretest, text="Oblicz docelowe S21", command=self.calc_gap_pretest).grid(row=1, column=0, columnspan=2, pady=5)
        
        self.lbl_gap_result = ttk.Label(lf_pretest, text="Docelowe S21 w piku: --- dB", font=("Arial", 11, "bold"), foreground="blue")
        self.lbl_gap_result.grid(row=2, column=0, columnspan=2, pady=5)

        info_text = ("* Rozmiar szczeliny [mm] ciężko wyliczyć bez znanej wartości Er.\n"
                     "  Zamiast tego użyj kryterium tłumienia: dobierz szczelinę tak,\n"
                     "  aby wierzchołek S21 znajdował się poniżej wyliczonej wartości.")
        ttk.Label(lf_pretest, text=info_text, font=("Arial", 9, "italic"), justify="left").grid(row=3, column=0, columnspan=2, pady=5, padx=5)

        # 3. Schemat układu
        lf_diagram = ttk.LabelFrame(top_container, text="3. Schemat układu")
        lf_diagram.grid(row=0, column=2, sticky="nsew", padx=5, pady=5)
        
        self.canvas_diag = tk.Canvas(lf_diagram, width=280, height=170, bg="#f8f9fa", highlightthickness=1, highlightbackground="#ccc")
        self.canvas_diag.pack(padx=10, pady=10, expand=True)
        self._draw_schematic()

        # 4. Akcje
        lf_actions = ttk.LabelFrame(top_container, text="4. Akcje")
        lf_actions.grid(row=0, column=3, sticky="nsew", padx=20, pady=5)
        
        btn_load = ttk.Button(lf_actions, text="Wczytaj plik .s2p", command=self.load_s2p)
        btn_load.pack(fill="x", padx=10, pady=(15, 5))
        
        btn_clear = ttk.Button(lf_actions, text="Wyczyść", command=self.clear_data)
        btn_clear.pack(fill="x", padx=10, pady=5)

        self.var_normalize = tk.BooleanVar(value=False)
        ttk.Checkbutton(lf_actions, text="Normalizuj wykres do 0 dB", variable=self.var_normalize, command=self.update_plot).pack(fill="x", padx=10, pady=10)

        # Tabela wyników
        table_frame = ttk.LabelFrame(self.frame, text="Wyniki")
        table_frame.pack(fill="x", padx=10, pady=5)

        cols = ("n", "f0", "bw", "q", "eps_eff", "dk", "df")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", height=2)
        
        self.tree.heading("n", text="Mod (n)")
        self.tree.heading("f0", text="f0 [MHz]")
        self.tree.heading("bw", text="BW -3dB [MHz]")
        self.tree.heading("q", text="Dobroć Q")
        self.tree.heading("eps_eff", text="eps_eff")
        self.tree.heading("dk", text="Dk (eps_r)")
        self.tree.heading("df", text="Df (tan delta)")

        self.tree.column("n", width=60, anchor="center")
        self.tree.column("f0", width=100, anchor="center")
        self.tree.column("bw", width=120, anchor="center")
        self.tree.column("q", width=100, anchor="center")
        self.tree.column("eps_eff", width=100, anchor="center")
        self.tree.column("dk", width=100, anchor="center")
        self.tree.column("df", width=100, anchor="center")
        
        self.tree.pack(fill="x", padx=5, pady=5)

        self.freqs = np.array([])
        self.s21_db = np.array([])
        self.detected_modes = []
        self.current_offset = 0.0

        plot_frame = ttk.Frame(self.frame)
        plot_frame.pack(fill="both", expand=True, padx=10, pady=5)

        self.fig, self.ax = plt.subplots(figsize=(8, 3))
        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_frame)
        self.canvas_widget = self.canvas.get_tk_widget()
        self.toolbar = ToolbarSaveOnly(self.canvas, plot_frame)
        self.toolbar.update()
        self.toolbar.pack(side="top", fill="x")
        self.canvas_widget.pack(fill="both", expand=True)
        
        self.scale = tk.Scale(
            plot_frame, from_=0, to=1000,
            orient="horizontal", showvalue=False, command=self.on_scale, font=("Arial", 12)
        )
        self.scale.pack(side="top", fill="x", pady=4)

        self.canvas.mpl_connect("motion_notify_event", self.on_hover)
        
        self.update_plot_empty()

    def _draw_schematic(self):
        cv = self.canvas_diag
        trace_color = "#34495e"
        annot_color = "#e74c3c"
        gap_color = "#2980b9"
        
        # Linie zasilające Port 1 i Port 2
        cv.create_line(10, 90, 82, 90, fill=trace_color, width=8)
        cv.create_text(25, 75, text="Port 1", font=("Arial", 9))
        
        cv.create_line(198, 90, 270, 90, fill=trace_color, width=8)
        cv.create_text(255, 75, text="Port 2", font=("Arial", 9))
        
        # Pierścień (Bounding box uwzględnia fakt, że szerokość 8 rysuje się do środka i na zewnątrz)
        cv.create_oval(90, 40, 190, 140, outline=trace_color, width=8)
        
        # Kropka środka
        cv.create_oval(137, 87, 143, 93, fill=annot_color, outline=annot_color)
        
        # Wymiar d/2 (promień od środka do POŁOWY ścieżki - czyli na brzeg bounding boxa)
        cv.create_line(140, 90, 140, 40, arrow=tk.LAST, fill=annot_color, width=2)
        cv.create_text(155, 65, text="d / 2", fill=annot_color, font=("Arial", 10, "bold"))
        
        # Oznaczenie grubości ścieżki w
        cv.create_line(230, 70, 230, 86, arrow=tk.LAST, fill="#27ae60", width=1.5)
        cv.create_line(230, 110, 230, 94, arrow=tk.LAST, fill="#27ae60", width=1.5)
        cv.create_text(242, 90, text="w", fill="#27ae60", font=("Arial", 10, "bold"))
        
        # Oznaczenie szczeliny sprzęgającej
        cv.create_text(84, 45, text="Szczelina", fill=gap_color, font=("Arial", 8, "bold"))
        cv.create_line(84, 55, 84, 82, arrow=tk.LAST, fill=gap_color, width=1.5)

    def calc_gap_pretest(self):
        try:
            err_pct = float(self.var_pre_err_q.get().replace(",", "."))
            if err_pct <= 0 or err_pct >= 100:
                raise ValueError()
                
            err_lin = err_pct / 100.0
            target_il_db = 20.0 * np.log10(err_lin)
            
            self.lbl_gap_result.config(text=f"Docelowe S21 w piku: <= {target_il_db:.1f} dB")
        except ValueError:
            messagebox.showerror("Błąd", "Wprowadź poprawną wartość błędu (0 < błąd < 100).")

    def clear_data(self):
        self.freqs = np.array([])
        self.s21_db = np.array([])
        self.detected_modes = []
        for row in self.tree.get_children():
            self.tree.delete(row)
        self.update_plot_empty()

    def _init_cursors(self):
        self.cursor_vline = self.ax.axvline(x=self.freqs[0] if len(self.freqs) else 0, color="blue", linestyle="--", alpha=0.7, visible=False)
        self.cursor_point, = self.ax.plot([0], [0], marker="o", color="blue", visible=False, zorder=15)
        self.cursor_annot = self.ax.annotate(
            "", xy=(0,0), xytext=(15, 0), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.3", fc="lightyellow", ec="blue", alpha=0.9), zorder=20
        )
        self.cursor_annot.set_visible(False)

    def on_scale(self, val):
        if len(self.freqs) == 0: return
        self.update_cursor(float(val))

    def update_cursor(self, target_f):
        if len(self.freqs) == 0: return
        
        xf = target_f
        yf_raw = np.interp(xf, self.freqs, self.s21_db)
        yf = yf_raw - self.current_offset

        self.cursor_vline.set_xdata([xf, xf])
        self.cursor_vline.set_visible(True)
        self.cursor_point.set_data([xf], [yf])
        self.cursor_point.set_visible(True)
        
        xlim = self.ax.get_xlim()
        mid_x = (xlim[0] + xlim[1]) / 2.0
        
        if xf > mid_x:
            self.cursor_annot.set_ha("right")
            self.cursor_annot.xytext = (-15, 0)
        else:
            self.cursor_annot.set_ha("left")
            self.cursor_annot.xytext = (15, 0)
            
        self.cursor_annot.xy = (xf, yf)
        
        freq_str = format_freq_dynamic(xf)
        self.cursor_annot.set_text(f"f = {freq_str}\nS21 = {yf:.2f} dB")
        self.cursor_annot.set_visible(True)
        
        self.canvas.draw_idle()

    def on_hover(self, event):
        if event.inaxes is not self.ax or len(self.freqs) == 0:
            if hasattr(self, 'cursor_vline') and self.cursor_vline in self.ax.lines:
                self.cursor_vline.set_visible(False)
                self.cursor_point.set_visible(False)
                self.cursor_annot.set_visible(False)
                self.canvas.draw_idle()
            return
        self.scale.set(event.xdata)

    def update_plot_empty(self):
        self.ax.clear()
        self.ax.set_title("Wykres S21 [dB] - Detekcja modu")
        self.ax.set_xlabel("Częstotliwość [MHz]")
        self.ax.set_ylabel("S21 [dB]")
        self.ax.set_xlim(0, 1000)
        self.ax.grid(True)
        self._init_cursors()
        self.canvas.draw()

    def interpolate_x(self, x1, x2, y1, y2, target_y):
        if y2 == y1: return x1
        return x1 + (target_y - y1) * (x2 - x1) / (y2 - y1)

    def load_s2p(self):
        path = filedialog.askopenfilename(title="Wybierz plik .s2p", filetypes=[("Pliki S2P", "*.s2p *.S2P")])
        if not path:
            return
            
        try:
            freqs, s21_linear = parse_touchstone_s2p_s21(path)
            
            if len(freqs) < 3:
                raise ValueError("Za mało danych w pliku S2P.")

            s21_linear = np.clip(s21_linear, 1e-12, None)
            s21_db = 20 * np.log10(s21_linear)

            peaks_idx, _ = find_peaks(s21_db, prominence=1.5, height=-60)

            if len(peaks_idx) == 0:
                messagebox.showwarning("Brak modów", "Nie wykryto żadnych wyraźnych rezonansów w podanym pliku.")
                return

            highest_peak_idx = max(peaks_idx, key=lambda idx: s21_db[idx])
            peaks_idx = [highest_peak_idx]

            self.detected_modes = []
            
            for idx in peaks_idx:
                f0 = freqs[idx]
                peak_db = s21_db[idx]
                target_db = peak_db - 3.0103

                idx_left = idx
                while idx_left > 0 and s21_db[idx_left] > target_db:
                    idx_left -= 1
                
                if idx_left < idx:
                    f_left = self.interpolate_x(freqs[idx_left], freqs[idx_left+1], 
                                                s21_db[idx_left], s21_db[idx_left+1], target_db)
                else:
                    f_left = f0

                idx_right = idx
                while idx_right < len(s21_db) - 1 and s21_db[idx_right] > target_db:
                    idx_right += 1
                
                if idx_right > idx:
                    f_right = self.interpolate_x(freqs[idx_right-1], freqs[idx_right], 
                                                 s21_db[idx_right-1], s21_db[idx_right], target_db)
                else:
                    f_right = f0

                bw = f_right - f_left
                q_val = f0 / bw if bw > 0 else 0.0

                self.detected_modes.append({
                    "f0": f0,
                    "peak_db": peak_db,
                    "f_left": f_left,
                    "f_right": f_right,
                    "target_db": target_db,
                    "bw": bw,
                    "q": q_val
                })

            self.freqs = freqs
            self.s21_db = s21_db
            
            self.calculate_and_update_table()
            self.update_plot()

        except Exception as e:
            messagebox.showerror("Błąd pliku", f"Nie udało się przetworzyć pliku .s2p:\n{str(e)}")

    def calculate_and_update_table(self):
        if not self.detected_modes:
            return

        for row in self.tree.get_children():
            self.tree.delete(row)

        try:
            d = float(self.var_d.get().replace(",", "."))
            w = float(self.var_w.get().replace(",", "."))
            h = float(self.var_h.get().replace(",", "."))
            n_start = int(self.var_n_start.get())
            
            if any(v <= 0 for v in [d, w, h, n_start]):
                raise ValueError()
        except ValueError:
            return

        L_m = np.pi * (d / 1000.0)
        u = w / h
        if u <= 1.0:
            F_u = 1.0 / np.sqrt(1.0 + 12.0 / u) + 0.04 * (1.0 - u)**2
        else:
            F_u = 1.0 / np.sqrt(1.0 + 12.0 / u)

        for i, mode in enumerate(self.detected_modes):
            current_n = n_start + i
            f0_hz = mode["f0"] * 1e6
            qd = mode["q"]

            eps_eff = ((current_n * C_LIGHT) / (L_m * f0_hz)) ** 2
            
            if eps_eff < 1.0:
                eps_r_str = "Błąd"
                tan_d_str = "---"
            else:
                eps_r = (2.0 * eps_eff - 1.0 + F_u) / (1.0 + F_u)
                
                if eps_r <= 1.0 or qd == 0:
                    tan_d_str = "---"
                else:
                    tan_d = (1.0 / qd) * (eps_r * (eps_eff - 1.0)) / (eps_eff * (eps_r - 1.0))
                    tan_d_str = f"{tan_d:.6f}"
                
                eps_r_str = f"{eps_r:.4f}"

            self.tree.insert("", "end", values=(
                current_n,
                f"{mode['f0']:.3f}",
                f"{mode['bw']:.3f}",
                f"{qd:.1f}",
                f"{eps_eff:.4f}",
                eps_r_str,
                tan_d_str
            ))

    def update_plot(self):
        self.ax.clear()
        
        self.current_offset = 0.0
        plot_s21 = self.s21_db.copy()
        
        if self.var_normalize.get() and len(plot_s21) > 0:
            self.current_offset = np.max(plot_s21)
            plot_s21 = plot_s21 - self.current_offset

        if self.detected_modes:
            f0 = self.detected_modes[0]["f0"]
            f0_str = format_freq_dynamic(f0)
            self.ax.set_title(f"Wykres S21 [dB] - Detekcja modu (f0 = {f0_str})")
        else:
            self.ax.set_title("Wykres S21 [dB] - Detekcja modu")
            
        self.ax.set_xlabel("Częstotliwość [MHz]")
        self.ax.set_ylabel("S21 [dB]")
        self.ax.grid(True)
        
        if len(self.freqs) > 0:
            self.ax.plot(self.freqs, plot_s21, color="darkmagenta", lw=1.5, label="S21 Zmierzone")
        
        try:
            n_start = int(self.var_n_start.get())
        except ValueError:
            n_start = 1

        for i, mode in enumerate(self.detected_modes):
            current_n = n_start + i
            f0 = mode["f0"]
            pdb = mode["peak_db"] - self.current_offset
            fl = mode["f_left"]
            fr = mode["f_right"]
            tdb = mode["target_db"] - self.current_offset
            
            self.ax.plot(f0, pdb, 'ro', markersize=6, label="Szczyt piku")
            self.ax.hlines(tdb, fl, fr, colors='green', lw=2, label="Szerokość -3dB")
            
            f0_str = format_freq_dynamic(f0)
            self.ax.annotate(f"Mod n={current_n}\n{f0_str}\n{pdb:.2f} dB", (f0, pdb), textcoords="offset points", xytext=(0,25), ha='center', va='bottom', fontsize=10, fontweight='bold', color='red')

        if len(self.freqs) > 0:
            handles, labels = self.ax.get_legend_handles_labels()
            by_label = dict(zip(labels, handles))
            if by_label:
                self.ax.legend(by_label.values(), by_label.keys(), loc='best')

        self.ax.relim()
        self.ax.autoscale_view()
        
        if len(self.freqs) > 0:
            self.ax.set_xlim(self.freqs[0], self.freqs[-1])
            
            y_min, y_max = self.ax.get_ylim()
            margin = (y_max - y_min) * 0.30
            self.ax.set_ylim(y_min, y_max + margin)
            
            span_f = self.freqs[-1] - self.freqs[0]
            res = max(span_f / 2000.0, 1e-6)
            self.scale.config(from_=self.freqs[0], to=self.freqs[-1], resolution=res)
            mid_f = float(self.freqs[len(self.freqs) // 2])
            self.scale.set(mid_f)
            
            self._init_cursors()
            self.update_cursor(mid_f)
            
        self.canvas.draw()


# --- Zakładka 6: Dobroć obwodu LC metodą filtru pasmowoprzepustowego (-3dB) ---
class LCQTab:
    def __init__(self, parent_notebook):
        self.frame = ttk.Frame(parent_notebook)
        parent_notebook.add(self.frame, text="Dobroć LC (Bandpass)")

        top_container = ttk.Frame(self.frame)
        top_container.pack(fill="x", padx=10, pady=5)

        title = ttk.Label(top_container, text="Wyznaczanie dobroci obwodu LC i pojemności sprzęgających (metoda -3dB)", font=("Arial", 14, "bold"))
        title.grid(row=0, column=0, columnspan=4, pady=(0, 10), sticky="w")

        lf_pretest = ttk.LabelFrame(top_container, text="1. Pre-Test: Dobór sprzężenia na podstawie dopuszczalnego błędu")
        lf_pretest.grid(row=1, column=0, sticky="nsew", padx=5, pady=5)

        ttk.Label(lf_pretest, text="Częstotliwość pracy (f0):").grid(row=0, column=0, sticky="w", pady=2, padx=5)
        self.var_pre_f = tk.StringVar(value="10")
        ttk.Entry(lf_pretest, textvariable=self.var_pre_f, width=8).grid(row=0, column=1, pady=2, padx=2)
        self.combo_pre_f = ttk.Combobox(lf_pretest, values=["Hz", "kHz", "MHz", "GHz"], width=5, state="readonly")
        self.combo_pre_f.set("MHz")
        self.combo_pre_f.grid(row=0, column=2, pady=2, padx=2)

        ttk.Label(lf_pretest, text="Indukcyjność (L):").grid(row=1, column=0, sticky="w", pady=2, padx=5)
        self.var_pre_l = tk.StringVar(value="100")
        ttk.Entry(lf_pretest, textvariable=self.var_pre_l, width=8).grid(row=1, column=1, pady=2, padx=2)
        self.combo_pre_l = ttk.Combobox(lf_pretest, values=["nH", "uH", "mH"], width=5, state="readonly")
        self.combo_pre_l.set("nH")
        self.combo_pre_l.grid(row=1, column=2, pady=2, padx=2)

        ttk.Label(lf_pretest, text="Szacowane Qu obwodu:").grid(row=2, column=0, sticky="w", pady=2, padx=5)
        self.var_pre_qu = tk.StringVar(value="200")
        ttk.Entry(lf_pretest, textvariable=self.var_pre_qu, width=8).grid(row=2, column=1, pady=2, padx=2)

        ttk.Label(lf_pretest, text="Dopuszczalny błąd (%):").grid(row=3, column=0, sticky="w", pady=2, padx=5)
        self.var_pre_err = tk.StringVar(value="5")
        ttk.Entry(lf_pretest, textvariable=self.var_pre_err, width=8).grid(row=3, column=1, pady=2, padx=2)

        ttk.Button(lf_pretest, text="Oblicz wymagane Cc i Tłumienie", command=self.calc_cc_pretest).grid(row=4, column=0, columnspan=3, pady=5)
        
        self.lbl_pre_result = ttk.Label(lf_pretest, text="Wynik Cc: ---  |  Docelowe S21: --- dB\nWymagane C do rezonansu (C_res): ---", font=("Arial", 11, "bold"), foreground="blue", justify="left")
        self.lbl_pre_result.grid(row=5, column=0, columnspan=3, pady=5)

        lf_measure = ttk.LabelFrame(top_container, text="2. Analiza pomiaru (Wczytaj .s2p po zmontowaniu układu)")
        lf_measure.grid(row=1, column=1, sticky="nsew", padx=10, pady=5)
        
        ttk.Label(lf_measure, text="Z0 toru pomiarowego [Ohm]:").grid(row=0, column=0, sticky="w", pady=5, padx=5)
        self.var_z0 = tk.StringVar(value="50.0")
        ttk.Entry(lf_measure, textvariable=self.var_z0, font=("Arial", 11), width=10).grid(row=0, column=1, pady=5, padx=5)

        ttk.Button(lf_measure, text="Wczytaj plik .s2p i analizuj", command=self.load_s2p).grid(row=1, column=0, columnspan=2, pady=10)
        
        ttk.Label(lf_measure, text="* Kalkulator pobiera L z sekcji Pre-Test.", font=("Arial", 9, "italic")).grid(row=2, column=0, columnspan=2, sticky="w", padx=5)

        # CHECKBOX NORMALIZACJI
        self.var_normalize = tk.BooleanVar(value=False)
        ttk.Checkbutton(lf_measure, text="Normalizuj wykres do 0 dB", variable=self.var_normalize, command=self.update_plot).grid(row=3, column=0, columnspan=2, sticky="w", padx=5, pady=2)

        lf_diagram = ttk.LabelFrame(top_container, text="3. Układ pomiarowy")
        lf_diagram.grid(row=1, column=2, sticky="nsew", padx=5, pady=5)
        
        self.canvas_diag = tk.Canvas(lf_diagram, width=320, height=180, bg="#f8f9fa", highlightthickness=1, highlightbackground="#ccc")
        self.canvas_diag.pack(padx=10, pady=10, expand=True)
        self._draw_schematic()

        table_frame = ttk.LabelFrame(self.frame, text="Zidentyfikowany rezonans z pliku S21 (tylko najwyższy)")
        table_frame.pack(fill="x", padx=10, pady=5)

        cols = ("f0", "il", "bw", "ql", "qu", "qe", "cc_calc")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", height=1)
        
        self.tree.heading("f0", text="f0 [MHz]")
        self.tree.heading("il", text="Tłumienie w piku [dB]")
        self.tree.heading("bw", text="BW -3dB [MHz]")
        self.tree.heading("ql", text="Dobroć Q_L")
        self.tree.heading("qu", text="Dobroć własna Q_U")
        self.tree.heading("qe", text="Faktyczne sprzężenie Q_e")
        self.tree.heading("cc_calc", text="Oszacowane C_c")

        for col in cols:
            self.tree.column(col, width=110, anchor="center")
        
        self.tree.pack(fill="x", padx=5, pady=5)

        self.freqs = np.array([])
        self.s21_db = np.array([])
        self.detected_modes = []
        self.current_offset = 0.0

        plot_frame = ttk.Frame(self.frame)
        plot_frame.pack(fill="both", expand=True, padx=10, pady=5)

        self.fig, self.ax = plt.subplots(figsize=(8, 3))
        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_frame)
        self.canvas_widget = self.canvas.get_tk_widget()
        self.toolbar = ToolbarSaveOnly(self.canvas, plot_frame)
        self.toolbar.update()
        self.toolbar.pack(side="top", fill="x")
        self.canvas_widget.pack(fill="both", expand=True)
        
        self.scale = tk.Scale(
            plot_frame, from_=0, to=1000,
            orient="horizontal", showvalue=False, command=self.on_scale, font=("Arial", 12)
        )
        self.scale.pack(side="top", fill="x", pady=4)

        # Bindowanie ruchu myszki w obrębie wykresu do kursora
        self.canvas.mpl_connect("motion_notify_event", self.on_hover)
        
        self.update_plot_empty()

    def _init_cursors(self):
        """Inicjalizacja kursora po każdym czyszczeniu wykresu (ax.clear)."""
        self.cursor_vline = self.ax.axvline(x=self.freqs[0] if len(self.freqs) else 0, color="blue", linestyle="--", alpha=0.7, visible=False)
        self.cursor_point, = self.ax.plot([0], [0], marker="o", color="blue", visible=False, zorder=15)
        self.cursor_annot = self.ax.annotate(
            "", xy=(0,0), xytext=(15, 0), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.3", fc="lightyellow", ec="blue", alpha=0.9), zorder=20
        )
        self.cursor_annot.set_visible(False)

    def _draw_schematic(self):
        cv = self.canvas_diag
        cv.create_text(25, 40, text="Port 1\n(50Ohm)", justify="center", font=("Arial", 9))
        cv.create_line(50, 40, 80, 40, width=2)
        cv.create_line(80, 30, 80, 50, width=2)
        cv.create_line(90, 30, 90, 50, width=2)
        cv.create_text(85, 20, text="Cc", font=("Arial", 9, "italic"))
        cv.create_line(90, 40, 160, 40, width=2)
        cv.create_oval(157, 37, 163, 43, fill="black")
        cv.create_line(160, 40, 230, 40, width=2)
        cv.create_line(230, 30, 230, 50, width=2)
        cv.create_line(240, 30, 240, 50, width=2)
        cv.create_text(235, 20, text="Cc", font=("Arial", 9, "italic"))
        cv.create_line(240, 40, 270, 40, width=2)
        cv.create_text(295, 40, text="Port 2\n(50Ohm)", justify="center", font=("Arial", 9))
        
        cv.create_line(160, 40, 160, 70, width=2)
        cv.create_line(120, 70, 200, 70, width=2)
        
        # L
        cv.create_line(120, 70, 120, 80, width=2)
        cv.create_arc(110, 80, 130, 100, start=90, extent=-180, style="arc", outline="black", width=2)
        cv.create_arc(110, 100, 130, 120, start=90, extent=-180, style="arc", outline="black", width=2)
        cv.create_arc(110, 120, 130, 140, start=90, extent=-180, style="arc", outline="black", width=2)
        cv.create_line(120, 140, 120, 150, width=2)
        cv.create_text(95, 110, text="L", font=("Arial", 11, "bold"))
        
        # C_res
        cv.create_line(200, 70, 200, 100, width=2)
        cv.create_line(190, 100, 210, 100, width=2)
        cv.create_line(190, 110, 210, 110, width=2)
        cv.create_line(200, 110, 200, 150, width=2)
        cv.create_text(250, 105, text="C_res", font=("Arial", 10, "bold"))
        
        # MASA
        cv.create_line(120, 150, 200, 150, width=2)
        cv.create_line(160, 150, 160, 160, width=2)
        
        # KROPKA WĘZŁA L/C z masą
        cv.create_oval(157, 147, 163, 153, fill="black")
        
        cv.create_line(150, 160, 170, 160, width=2)
        cv.create_line(155, 165, 165, 165, width=2)
        cv.create_line(158, 170, 162, 170, width=2)

    def _format_capacitance(self, val_farad):
        if val_farad is None or np.isnan(val_farad) or np.isinf(val_farad) or val_farad <= 0:
            return "---"
        if val_farad < 1e-12:
            return f"{val_farad * 1e15:.4g} fF"
        elif val_farad < 1e-9:
            return f"{val_farad * 1e12:.4g} pF"
        else:
            return f"{val_farad * 1e9:.4g} nF"

    def calc_cc_pretest(self):
        try:
            f_val = float(self.var_pre_f.get().replace(",", "."))
            l_val = float(self.var_pre_l.get().replace(",", "."))
            qu_est = float(self.var_pre_qu.get().replace(",", "."))
            err_pct = float(self.var_pre_err.get().replace(",", "."))
            z0 = 50.0
            
            if f_val <= 0 or l_val <= 0 or qu_est <= 0 or err_pct <= 0 or err_pct >= 100:
                raise ValueError()

            err_lin = err_pct / 100.0
            target_il_db = 20.0 * np.log10(err_lin)
            qe_req = qu_est * (1.0 - err_lin) / err_lin

            f_mult = {"Hz": 1, "kHz": 1e3, "MHz": 1e6, "GHz": 1e9}[self.combo_pre_f.get()]
            f_hz = f_val * f_mult

            l_mult = {"nH": 1e-9, "uH": 1e-6, "mH": 1e-3}[self.combo_pre_l.get()]
            L = l_val * l_mult

            w0 = 2.0 * np.pi * f_hz
            
            denominator = 2.0 * (w0**3) * L * z0 * qe_req
            cc_farad = np.sqrt(1.0 / denominator)
            cres_farad = 1.0 / ((w0**2) * L)
            
            cc_str = self._format_capacitance(cc_farad)
            cres_str = self._format_capacitance(cres_farad)

            result_text = f"Wynik Cc: {cc_str}  |  Docelowe S21: {target_il_db:.1f} dB\nWymagane C do rezonansu (C_res): {cres_str}"
            self.lbl_pre_result.config(text=result_text)

        except ValueError:
            messagebox.showerror("Błąd", "Wprowadź poprawne wartości większe od zera (błąd musi być < 100%).")
        except KeyError:
             messagebox.showerror("Błąd", "Nieznana jednostka w module Pre-Test.")

    def on_scale(self, val):
        if len(self.freqs) == 0: return
        self.update_cursor(float(val))

    def update_cursor(self, target_f):
        if len(self.freqs) == 0: return
        
        xf = target_f
        # Płynna interpolacja wartości Y dla zadanego X
        yf_raw = np.interp(xf, self.freqs, self.s21_db)
        yf = yf_raw - self.current_offset

        self.cursor_vline.set_xdata([xf, xf])
        self.cursor_vline.set_visible(True)
        self.cursor_point.set_data([xf], [yf])
        self.cursor_point.set_visible(True)
        
        xlim = self.ax.get_xlim()
        mid_x = (xlim[0] + xlim[1]) / 2.0
        
        # Dynamiczna pozycja dymka
        if xf > mid_x:
            self.cursor_annot.set_ha("right")
            self.cursor_annot.xytext = (-15, 0)
        else:
            self.cursor_annot.set_ha("left")
            self.cursor_annot.xytext = (15, 0)
            
        self.cursor_annot.xy = (xf, yf)
        
        freq_str = format_freq_dynamic(xf)
        self.cursor_annot.set_text(f"f = {freq_str}\nS21 = {yf:.2f} dB")
        self.cursor_annot.set_visible(True)
        
        self.canvas.draw_idle()

    def on_hover(self, event):
        # Jesli kursor wyleci poza osie wykresu, upewniamy się, że obiekty istnieją i je chowamy
        if event.inaxes is not self.ax or len(self.freqs) == 0:
            if hasattr(self, 'cursor_vline') and self.cursor_vline in self.ax.lines:
                self.cursor_vline.set_visible(False)
                self.cursor_point.set_visible(False)
                self.cursor_annot.set_visible(False)
                self.canvas.draw_idle()
            return
        self.scale.set(event.xdata)

    def update_plot_empty(self):
        self.ax.clear()
        self.ax.set_title("Wykres S21 [dB] - Rezonans LC (metoda -3dB)")
        self.ax.set_xlabel("Częstotliwość [MHz]")
        self.ax.set_ylabel("S21 [dB]")
        self.ax.set_xlim(0, 1000)
        self.ax.grid(True)
        self._init_cursors()
        self.canvas.draw()

    def interpolate_x(self, x1, x2, y1, y2, target_y):
        if y2 == y1: return x1
        return x1 + (target_y - y1) * (x2 - x1) / (y2 - y1)

    def load_s2p(self):
        path = filedialog.askopenfilename(title="Wybierz plik .s2p z pomiarem S21 obwodu LC", filetypes=[("Pliki S2P", "*.s2p *.S2P")])
        if not path:
            return
            
        try:
            freqs, s21_linear = parse_touchstone_s2p_s21(path)
            
            if len(freqs) < 3:
                raise ValueError("Za mało danych w pliku S2P.")

            s21_linear = np.clip(s21_linear, 1e-12, None)
            s21_db = 20 * np.log10(s21_linear)

            peaks_idx, _ = find_peaks(s21_db, prominence=2.0, height=-70)

            if len(peaks_idx) == 0:
                messagebox.showwarning("Brak rezonansów", "Nie wykryto pików odpowiadających rezonansowi LC.")
                return

            highest_peak_idx = max(peaks_idx, key=lambda idx: s21_db[idx])
            peaks_idx = [highest_peak_idx]

            self.detected_modes = []
            
            for idx in peaks_idx:
                f0 = freqs[idx]
                peak_db = s21_db[idx]
                target_db = peak_db - 3.0103

                idx_left = idx
                while idx_left > 0 and s21_db[idx_left] > target_db:
                    idx_left -= 1
                f_left = self.interpolate_x(freqs[idx_left], freqs[idx_left+1], s21_db[idx_left], s21_db[idx_left+1], target_db) if idx_left < idx else f0

                idx_right = idx
                while idx_right < len(s21_db) - 1 and s21_db[idx_right] > target_db:
                    idx_right += 1
                f_right = self.interpolate_x(freqs[idx_right-1], freqs[idx_right], s21_db[idx_right-1], s21_db[idx_right], target_db) if idx_right > idx else f0

                bw = f_right - f_left
                q_l = f0 / bw if bw > 0 else 0.0

                self.detected_modes.append({
                    "f0": f0,
                    "peak_db": peak_db,
                    "f_left": f_left,
                    "f_right": f_right,
                    "target_db": target_db,
                    "bw": bw,
                    "ql": q_l
                })

            self.freqs = freqs
            self.s21_db = s21_db
            
            self.calculate_and_update_table()
            self.update_plot()

        except Exception as e:
            messagebox.showerror("Błąd", f"Nie udało się przetworzyć pliku:\n{str(e)}")

    def calculate_and_update_table(self):
        for row in self.tree.get_children():
            self.tree.delete(row)

        try:
            l_val = float(self.var_pre_l.get().replace(",", "."))
            l_mult = {"nH": 1e-9, "uH": 1e-6, "mH": 1e-3}[self.combo_pre_l.get()]
            L = l_val * l_mult
            Z0 = float(self.var_z0.get().replace(",", "."))
        except ValueError:
            messagebox.showerror("Błąd", "Nieprawidłowa wartość indukcyjności L (w Pre-Test) lub impedancji Z0.")
            return

        for mode in self.detected_modes:
            f0 = mode["f0"]
            bw = mode["bw"]
            peak_db = mode["peak_db"]
            ql = mode["ql"]
            
            s21_lin = 10 ** (peak_db / 20.0)
            
            qu = ql / (1.0 - s21_lin) if s21_lin < 1.0 else float('inf')
            qe = ql / s21_lin if s21_lin > 0 else float('inf')

            w0 = 2.0 * np.pi * f0 * 1e6
            denominator = 2.0 * (w0**3) * L * Z0 * qe
            
            cc_str = "---"
            if denominator > 0 and qe != float('inf'):
                cc_val = np.sqrt(1.0 / denominator)
                cc_str = self._format_capacitance(cc_val)

            self.tree.insert("", "end", values=(
                f"{f0:.3f}",
                f"{peak_db:.2f}",
                f"{bw:.3f}",
                f"{ql:.1f}",
                f"{qu:.1f}" if qu != float('inf') else "---",
                f"{qe:.1f}" if qe != float('inf') else "---",
                cc_str
            ))

    def update_plot(self):
        self.ax.clear()
        
        self.current_offset = 0.0
        plot_s21 = self.s21_db.copy()
        
        if self.var_normalize.get() and len(plot_s21) > 0:
            self.current_offset = np.max(plot_s21)
            plot_s21 = plot_s21 - self.current_offset
            
        if self.detected_modes:
            f0 = self.detected_modes[0]["f0"]
            f0_str = format_freq_dynamic(f0)
            self.ax.set_title(f"Wykres S21 [dB] - Rezonans LC (f0 = {f0_str}, metoda -3dB)")
        else:
            self.ax.set_title("Wykres S21 [dB] - Rezonans LC (metoda -3dB)")
            
        self.ax.set_xlabel("Częstotliwość [MHz]")
        self.ax.set_ylabel("S21 [dB]")
        self.ax.grid(True)
        
        if len(self.freqs) > 0:
            self.ax.plot(self.freqs, plot_s21, color="darkmagenta", lw=1.5, label="S21 Zmierzone")

        for mode in self.detected_modes:
            f0 = mode["f0"]
            pdb = mode["peak_db"] - self.current_offset
            fl = mode["f_left"]
            fr = mode["f_right"]
            tdb = mode["target_db"] - self.current_offset
            
            # Czerwony punkt szczytowy na stałe
            self.ax.plot(f0, pdb, 'ro', markersize=6, label="Szczyt piku")
            self.ax.hlines(tdb, fl, fr, colors='green', lw=2, label="Szerokość -3dB")
            
            f0_str = format_freq_dynamic(f0)
            # Parametr va='bottom' + xytext=(0, 25) wyrzuca napis zdecydowanie wyżej, zeby nie właził w tytuł
            self.ax.annotate(f"Szczyt:\n{f0_str}\n{pdb:.2f} dB", (f0, pdb), textcoords="offset points", xytext=(0, 25), ha='center', va='bottom', fontsize=10, fontweight='bold', color='red')

        if len(self.freqs) > 0:
            # Mechanizm zapewniajacy tylko jedna pozycje dla danego stringa w legendzie
            handles, labels = self.ax.get_legend_handles_labels()
            by_label = dict(zip(labels, handles))
            if by_label:
                self.ax.legend(by_label.values(), by_label.keys(), loc='best')

        self.ax.relim()
        self.ax.autoscale_view()
        
        if len(self.freqs) > 0:
            self.ax.set_xlim(self.freqs[0], self.freqs[-1])
            # Wymuszony, potężny zapas z góry, aby statyczny tekst (Szczyt:...) miał mnóstwo miejsca i nie wszedł w tytuł
            y_min, y_max = self.ax.get_ylim()
            margin = (y_max - y_min) * 0.30
            self.ax.set_ylim(y_min, y_max + margin)
            
            span_f = self.freqs[-1] - self.freqs[0]
            res = max(span_f / 2000.0, 1e-6)
            self.scale.config(from_=self.freqs[0], to=self.freqs[-1], resolution=res)
            mid_f = float(self.freqs[len(self.freqs) // 2])
            self.scale.set(mid_f)
            
            self._init_cursors() # Ponowna inicjalizacja kursora po czyszczeniu osi!
            self.update_cursor(mid_f)
            
        self.canvas.draw()


if __name__ == "__main__":
    BASE_NAME = "Brak_danych"
    OUTPUT_PNG = os.path.join(APP_DIR, "wykres_kalibracji.png")

    def on_load_file(new_file):
        global BASE_NAME, OUTPUT_PNG
        try:
            new_data = parse_cal_file(new_file)
        except Exception as e:
            messagebox.showerror("Błąd wczytania", f"Nie udało się wczytać pliku kalibracyjnego.\nPlik może być uszkodzony lub ma nieobsługiwany format.\n\nSzczegóły: {e}")
            return

        BASE_NAME = os.path.splitext(os.path.basename(new_file))[0]
        OUTPUT_PNG = os.path.join(APP_DIR, BASE_NAME + ".png")

        new_series = build_series_from_data(new_data)
        tab_analysis.update_data(new_data["freqs_MHz"], new_series, save_path=OUTPUT_PNG)
        root.title(f"VNATool – {BASE_NAME} v.1.01")

    def on_closing():
        try:
            plt.close('all')
            root.quit()
            root.destroy()
        except Exception:
            pass
        finally:
            sys.exit(0)

    root = tk.Tk()
    root.title("VNATool v.1.01")

    apply_app_icon(root)

    root.state('zoomed')
    root.protocol("WM_DELETE_WINDOW", on_closing)

    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True)

    empty_data = get_empty_cal_data()
    all_series = build_series_from_data(empty_data)

    tab_analysis = PlotTab(
        notebook, empty_data["freqs_MHz"], all_series, title="Analiza wzorców kalibracyjnych",
        x_label="Częstotliwość [MHz]", y_label="Wartość (° / Ohm)",
        save_path=OUTPUT_PNG, extra_hlines=[165.0, -165.0], on_load_file=on_load_file
    )

    tab_smith = SmithTab(notebook)
    tab_touchstone = TouchstoneAnalyzerTab(notebook)
    tab_eps = DielectricConstantTab(notebook)
    tab_q = QTab(notebook)
    tab_lc = LCQTab(notebook)

    root.mainloop()
