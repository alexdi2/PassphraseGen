import json
import math
import secrets
import threading
import urllib.error
import urllib.request
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

EFF_SHORT_URL = "https://www.eff.org/files/2016/09/08/eff_short_wordlist_1.txt"
EFF_LARGE_URL = "https://www.eff.org/files/2016/07/18/eff_large_wordlist.txt"
DEFAULT_SPECIALS = "!@#$%^&*?+="
CONFUSED_CHARS = frozenset("0O1lI|")
MIN_WORD_CHARS = 3

SCRIPT_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = SCRIPT_DIR / "passgen_settings.json"


def get_wordlist_dir() -> Path:
    """Use a local ./wordlists folder if writable, otherwise fall back to home."""
    local_dir = SCRIPT_DIR / "wordlists"
    try:
        local_dir.mkdir(parents=True, exist_ok=True)
        test_file = local_dir / ".write_test"
        test_file.touch()
        test_file.unlink()
        return local_dir
    except OSError:
        fallback = Path.home() / ".passgen_wordlists"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def parse_wordlist_file(path: Path) -> list[str]:
    """
    Parse EFF diceware format ('11111\\tword') or plain one-word-per-line .txt files.
    Enforces a 3-character minimum and deduplicates while preserving order.
    """
    words: list[str] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 2 and parts[0].isdigit():
                candidate = parts[1]
            else:
                candidate = parts[0]
            cleaned = "".join(ch for ch in candidate if ch.isalpha()).lower()
            if len(cleaned) >= MIN_WORD_CHARS and cleaned not in seen:
                seen.add(cleaned)
                words.append(cleaned)
    return words


def download_file(url: str, dest: Path) -> None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (PassphraseGenerator/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = resp.read()
    dest.write_bytes(data)


class PassphraseGeneratorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Passphrase Generator 1.0")
        self.root.minsize(800, 740)

        self.wordlist_dir = get_wordlist_dir()
        self.default_simple_path = self.wordlist_dir / "eff_short_wordlist_1.txt"
        self.default_all_path = self.wordlist_dir / "eff_large_wordlist.txt"

        self.simple_words_cache: list[str] = []
        self.all_words_cache: list[str] = []
        self.generated_passphrases: list[str] = []
        self._save_after_id: str | None = None
        self._loading_settings = False

        self._init_variables()
        self._load_settings()
        self._build_ui()
        self._bind_traces()
        self._update_control_states()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._startup_load_or_download)

    def _init_variables(self) -> None:
        self.var_simple_only = tk.BooleanVar(value=True)
        self.var_simple_path = tk.StringVar(value=str(self.default_simple_path))
        self.var_all_path = tk.StringVar(value=str(self.default_all_path))

        self.var_min_words = tk.StringVar(value="4")
        self.var_max_words = tk.StringVar(value="6")
        self.var_max_word_len = tk.StringVar(value="9")
        self.var_min_pass_len = tk.StringVar(value="18")
        self.var_max_pass_len = tk.StringVar(value="42")
        self.var_capitalize = tk.BooleanVar(value=True)
        self.var_exclude_confused = tk.BooleanVar(value=False)

        self.var_use_sep = tk.BooleanVar(value=True)
        self.var_sep_chars = tk.StringVar(value="-_.")
        self.var_vary_sep_per_word = tk.BooleanVar(value=False)

        self.var_use_num = tk.BooleanVar(value=True)
        self.var_num_placement = tk.StringVar(value="random")  # "end" or "random"
        self.var_num_min_digits = tk.StringVar(value="1")
        self.var_num_max_digits = tk.StringVar(value="2")

        self.var_use_spec = tk.BooleanVar(value=True)
        self.var_spec_placement = tk.StringVar(value="random")  # "end" or "random"
        self.var_spec_min_chars = tk.StringVar(value="1")
        self.var_spec_max_chars = tk.StringVar(value="1")
        self.var_spec_allowed = tk.StringVar(value=DEFAULT_SPECIALS)

        self.var_gen_count = tk.StringVar(value="10")
        self.var_status = tk.StringVar(value="Initializing...")
        self.var_pool_info = tk.StringVar(value="Word pool: loading...")

        self._setting_vars: dict[str, tk.Variable] = {
            "simple_only": self.var_simple_only,
            "simple_path": self.var_simple_path,
            "all_path": self.var_all_path,
            "min_words": self.var_min_words,
            "max_words": self.var_max_words,
            "max_word_len": self.var_max_word_len,
            "min_pass_len": self.var_min_pass_len,
            "max_pass_len": self.var_max_pass_len,
            "capitalize": self.var_capitalize,
            "exclude_confused": self.var_exclude_confused,
            "use_sep": self.var_use_sep,
            "sep_chars": self.var_sep_chars,
            "vary_sep_per_word": self.var_vary_sep_per_word,
            "use_num": self.var_use_num,
            "num_placement": self.var_num_placement,
            "num_min_digits": self.var_num_min_digits,
            "num_max_digits": self.var_num_max_digits,
            "use_spec": self.var_use_spec,
            "spec_placement": self.var_spec_placement,
            "spec_min_chars": self.var_spec_min_chars,
            "spec_max_chars": self.var_spec_max_chars,
            "spec_allowed": self.var_spec_allowed,
            "gen_count": self.var_gen_count,
        }

    # --- Settings Persistence ---

    def _load_settings(self) -> None:
        if not SETTINGS_PATH.is_file():
            return
        self._loading_settings = True
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            for key, var in self._setting_vars.items():
                if key not in data:
                    continue
                val = data[key]
                if isinstance(var, tk.BooleanVar):
                    var.set(bool(val))
                else:
                    var.set(str(val))
        except (OSError, json.JSONDecodeError, tk.TclError):
            pass
        finally:
            self._loading_settings = False

    def _schedule_save_settings(self) -> None:
        if self._loading_settings:
            return
        if self._save_after_id is not None:
            self.root.after_cancel(self._save_after_id)
        self._save_after_id = self.root.after(250, self._save_settings_now)

    def _save_settings_now(self) -> None:
        if self._save_after_id is not None:
            try:
                self.root.after_cancel(self._save_after_id)
            except tk.TclError:
                pass
            self._save_after_id = None

        payload = {key: var.get() for key, var in self._setting_vars.items()}
        try:
            SETTINGS_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _on_close(self) -> None:
        self._save_settings_now()
        self.root.destroy()

    # --- UI Construction ---

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill="both", expand=True)

        # --- 1. Wordlists Section ---
        lf_words = ttk.LabelFrame(main, text="Wordlists (3-char minimum enforced)", padding=8)
        lf_words.pack(fill="x", pady=(0, 8))
        lf_words.columnconfigure(1, weight=1)

        ttk.Checkbutton(
            lf_words,
            text="Simple words (uses Simple wordlist when checked, All wordlist when unchecked)",
            variable=self.var_simple_only,
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))

        ttk.Label(lf_words, text="Simple words path:").grid(row=1, column=0, sticky="w", padx=(0, 6))
        ttk.Entry(lf_words, textvariable=self.var_simple_path).grid(row=1, column=1, sticky="ew", padx=(0, 6))
        ttk.Button(lf_words, text="Browse...", command=lambda: self._browse_file(self.var_simple_path, True)).grid(
            row=1, column=2, sticky="e"
        )

        ttk.Label(lf_words, text="All words path:").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=(4, 0))
        ttk.Entry(lf_words, textvariable=self.var_all_path).grid(
            row=2, column=1, sticky="ew", padx=(0, 6), pady=(4, 0)
        )
        ttk.Button(lf_words, text="Browse...", command=lambda: self._browse_file(self.var_all_path, False)).grid(
            row=2, column=2, sticky="e", pady=(4, 0)
        )

        pool_row = ttk.Frame(lf_words)
        pool_row.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        ttk.Label(pool_row, textvariable=self.var_pool_info).pack(side="left")
        self.btn_redownload = ttk.Button(
            pool_row, text="Download / Reset EFF Lists", command=self._force_redownload
        )
        self.btn_redownload.pack(side="right")

        # --- 2. Rules & Formatting Grid ---
        mid = ttk.Frame(main)
        mid.pack(fill="x", pady=(0, 8))
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=1)

        # Left column: Word & Length Rules + Separator
        left_col = ttk.Frame(mid)
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        lf_len = ttk.LabelFrame(left_col, text="Word & Length Rules", padding=8)
        lf_len.pack(fill="x", pady=(0, 8))

        self._add_spin_row(lf_len, 0, "Min words:", self.var_min_words, 1, 30, "Max words:", self.var_max_words, 1, 30)
        self._add_spin_row(
            lf_len, 1, "Min pass length:", self.var_min_pass_len, 3, 200, "Max pass length:", self.var_max_pass_len, 3, 200
        )

        row2 = ttk.Frame(lf_len)
        row2.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        ttk.Label(row2, text="Max word length:").pack(side="left")
        ttk.Spinbox(row2, from_=3, to=30, width=5, textvariable=self.var_max_word_len).pack(side="left", padx=(6, 14))
        ttk.Checkbutton(row2, text="Capitalize every word", variable=self.var_capitalize).pack(side="left")

        ttk.Checkbutton(
            lf_len,
            text="Exclude easily confused chars (0, O, 1, l, I, |) — case-aware on words",
            variable=self.var_exclude_confused,
        ).grid(row=3, column=0, columnspan=4, sticky="w", pady=(6, 0))

        lf_sep = ttk.LabelFrame(left_col, text="Separator Options", padding=8)
        lf_sep.pack(fill="x")

        ttk.Checkbutton(
            lf_sep,
            text="Include separator (blank = none; multiple = random)",
            variable=self.var_use_sep,
            command=self._update_control_states,
        ).pack(anchor="w")

        sep_sub = ttk.Frame(lf_sep)
        sep_sub.pack(fill="x", pady=(4, 0))
        ttk.Label(sep_sub, text="Separator char(s):").pack(side="left")
        self.ent_sep = ttk.Entry(sep_sub, textvariable=self.var_sep_chars, width=12)
        self.ent_sep.pack(side="left", padx=(6, 12))
        self.chk_vary_sep = ttk.Checkbutton(
            sep_sub, text="Vary per word", variable=self.var_vary_sep_per_word
        )
        self.chk_vary_sep.pack(side="left")

        # Right column: Number + Special Character
        right_col = ttk.Frame(mid)
        right_col.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        lf_num = ttk.LabelFrame(right_col, text="Number Options (at most 1 number chunk)", padding=8)
        lf_num.pack(fill="x", pady=(0, 8))

        ttk.Checkbutton(
            lf_num, text="Include number", variable=self.var_use_num, command=self._update_control_states
        ).grid(row=0, column=0, columnspan=4, sticky="w")

        self.num_widgets: list[tk.Widget] = []
        r_num1 = ttk.Frame(lf_num)
        r_num1.grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 2))
        lbl_np = ttk.Label(r_num1, text="Placement:")
        lbl_np.pack(side="left", padx=(0, 6))
        rb_ne = ttk.Radiobutton(r_num1, text="At end", variable=self.var_num_placement, value="end")
        rb_nr = ttk.Radiobutton(
            r_num1, text="Random (before/after any word)", variable=self.var_num_placement, value="random"
        )
        rb_ne.pack(side="left", padx=(0, 8))
        rb_nr.pack(side="left")

        r_num2 = ttk.Frame(lf_num)
        r_num2.grid(row=2, column=0, columnspan=4, sticky="w", pady=(2, 0))
        lbl_nd1 = ttk.Label(r_num2, text="Min digits:")
        sb_nd1 = ttk.Spinbox(r_num2, from_=1, to=10, width=5, textvariable=self.var_num_min_digits)
        lbl_nd2 = ttk.Label(r_num2, text="Max digits:")
        sb_nd2 = ttk.Spinbox(r_num2, from_=1, to=10, width=5, textvariable=self.var_num_max_digits)
        lbl_nd1.pack(side="left")
        sb_nd1.pack(side="left", padx=(6, 12))
        lbl_nd2.pack(side="left")
        sb_nd2.pack(side="left", padx=(6, 0))
        self.num_widgets.extend([lbl_np, rb_ne, rb_nr, lbl_nd1, sb_nd1, lbl_nd2, sb_nd2])

        lf_spec = ttk.LabelFrame(right_col, text="Special Character Options (at most 1 chunk)", padding=8)
        lf_spec.pack(fill="x")

        ttk.Checkbutton(
            lf_spec,
            text="Include special character",
            variable=self.var_use_spec,
            command=self._update_control_states,
        ).grid(row=0, column=0, columnspan=4, sticky="w")

        self.spec_widgets: list[tk.Widget] = []
        r_sp1 = ttk.Frame(lf_spec)
        r_sp1.grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 2))
        lbl_sp = ttk.Label(r_sp1, text="Placement:")
        rb_se = ttk.Radiobutton(r_sp1, text="At end", variable=self.var_spec_placement, value="end")
        rb_sr = ttk.Radiobutton(
            r_sp1, text="Random (before/after any word)", variable=self.var_spec_placement, value="random"
        )
        lbl_sp.pack(side="left", padx=(0, 6))
        rb_se.pack(side="left", padx=(0, 8))
        rb_sr.pack(side="left")

        r_sp2 = ttk.Frame(lf_spec)
        r_sp2.grid(row=2, column=0, columnspan=4, sticky="w", pady=(2, 2))
        lbl_sc1 = ttk.Label(r_sp2, text="Min chars:")
        sb_sc1 = ttk.Spinbox(r_sp2, from_=1, to=10, width=5, textvariable=self.var_spec_min_chars)
        lbl_sc2 = ttk.Label(r_sp2, text="Max chars:")
        sb_sc2 = ttk.Spinbox(r_sp2, from_=1, to=10, width=5, textvariable=self.var_spec_max_chars)
        lbl_sc1.pack(side="left")
        sb_sc1.pack(side="left", padx=(6, 12))
        lbl_sc2.pack(side="left")
        sb_sc2.pack(side="left", padx=(6, 0))

        r_sp3 = ttk.Frame(lf_spec)
        r_sp3.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(2, 0))
        lbl_sa = ttk.Label(r_sp3, text="Allowed chars:")
        ent_sa = ttk.Entry(r_sp3, textvariable=self.var_spec_allowed, width=22)
        lbl_sa.pack(side="left")
        ent_sa.pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.spec_widgets.extend([lbl_sp, rb_se, rb_sr, lbl_sc1, sb_sc1, lbl_sc2, sb_sc2, lbl_sa, ent_sa])

        # --- 3. Action Bar ---
        action_bar = ttk.Frame(main)
        action_bar.pack(fill="x", pady=(0, 8))

        ttk.Label(action_bar, text="Generate count:").pack(side="left")
        ttk.Spinbox(action_bar, from_=1, to=100, width=5, textvariable=self.var_gen_count).pack(
            side="left", padx=(6, 14)
        )
        self.btn_generate = ttk.Button(action_bar, text="Generate Passphrases", command=self.generate_passphrases)
        self.btn_generate.pack(side="left")

        ttk.Button(action_bar, text="Copy All", command=self.copy_all).pack(side="right")

        # --- 4. Results Area (Scrollable) ---
        lf_res = ttk.LabelFrame(main, text="Generated Passphrases", padding=6)
        lf_res.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(lf_res, highlightthickness=0)
        scrollbar = ttk.Scrollbar(lf_res, orient="vertical", command=self.canvas.yview)
        self.results_inner = ttk.Frame(self.canvas)

        self.results_inner.bind(
            "<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        self.canvas_window = self.canvas.create_window((0, 0), window=self.results_inner, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.bind(
            "<Configure>", lambda e: self.canvas.itemconfigure(self.canvas_window, width=e.width)
        )

        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.canvas.bind("<Enter>", lambda _e: self._bind_mousewheel(True))
        self.canvas.bind("<Leave>", lambda _e: self._bind_mousewheel(False))

        # --- 5. Status Bar ---
        status_bar = ttk.Label(main, textvariable=self.var_status, relief="sunken", anchor="w", padding=(6, 3))
        status_bar.pack(fill="x", pady=(6, 0))

    def _add_spin_row(
        self,
        parent: ttk.Widget,
        row: int,
        lbl1: str,
        var1: tk.StringVar,
        min1: int,
        max1: int,
        lbl2: str,
        var2: tk.StringVar,
        min2: int,
        max2: int,
    ) -> None:
        ttk.Label(parent, text=lbl1).grid(row=row, column=0, sticky="w", pady=2)
        ttk.Spinbox(parent, from_=min1, to=max1, width=5, textvariable=var1).grid(
            row=row, column=1, sticky="w", padx=(6, 14), pady=2
        )
        ttk.Label(parent, text=lbl2).grid(row=row, column=2, sticky="w", pady=2)
        ttk.Spinbox(parent, from_=min2, to=max2, width=5, textvariable=var2).grid(
            row=row, column=3, sticky="w", padx=(6, 0), pady=2
        )

    def _bind_traces(self) -> None:
        pool_affecting = {"simple_only", "max_word_len", "capitalize", "exclude_confused"}
        for key, var in self._setting_vars.items():
            if key in pool_affecting:
                var.trace_add("write", lambda *_: (self._refresh_pool_info(), self._schedule_save_settings()))
            else:
                var.trace_add("write", lambda *_: self._schedule_save_settings())

    def _bind_mousewheel(self, active: bool) -> None:
        if active:
            self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
            self.canvas.bind_all("<Button-4>", lambda _e: self.canvas.yview_scroll(-1, "units"))
            self.canvas.bind_all("<Button-5>", lambda _e: self.canvas.yview_scroll(1, "units"))
        else:
            self.canvas.unbind_all("<MouseWheel>")
            self.canvas.unbind_all("<Button-4>")
            self.canvas.unbind_all("<Button-5>")

    def _on_mousewheel(self, event: tk.Event) -> None:
        delta = -1 if event.delta > 0 else 1
        if abs(event.delta) >= 120:
            delta = -int(event.delta / 120)
        self.canvas.yview_scroll(delta, "units")

    def _update_control_states(self) -> None:
        sep_state = "normal" if self.var_use_sep.get() else "disabled"
        self.ent_sep.configure(state=sep_state)
        self.chk_vary_sep.configure(state=sep_state)

        num_state = "normal" if self.var_use_num.get() else "disabled"
        for w in self.num_widgets:
            w.configure(state=num_state)

        spec_state = "normal" if self.var_use_spec.get() else "disabled"
        for w in self.spec_widgets:
            w.configure(state=spec_state)

    # --- Wordlist Loading & Downloading ---

    def _startup_load_or_download(self) -> None:
        simple_path = Path(self.var_simple_path.get())
        all_path = Path(self.var_all_path.get())

        missing = []
        if simple_path == self.default_simple_path and not simple_path.is_file():
            missing.append(("simple", EFF_SHORT_URL, simple_path))
        if all_path == self.default_all_path and not all_path.is_file():
            missing.append(("all", EFF_LARGE_URL, all_path))

        if missing:
            self._download_lists_async(missing)
        else:
            self._load_both_from_paths()
            self.var_status.set("Wordlists loaded and ready.")

    def _force_redownload(self) -> None:
        self.var_simple_path.set(str(self.default_simple_path))
        self.var_all_path.set(str(self.default_all_path))
        targets = [
            ("simple", EFF_SHORT_URL, self.default_simple_path),
            ("all", EFF_LARGE_URL, self.default_all_path),
        ]
        self._download_lists_async(targets)

    def _download_lists_async(self, targets: list[tuple[str, str, Path]]) -> None:
        self.btn_redownload.configure(state="disabled")
        self.var_status.set("Downloading EFF wordlists...")

        def worker() -> None:
            errors: list[str] = []
            for label, url, dest in targets:
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    download_file(url, dest)
                except (urllib.error.URLError, OSError, TimeoutError) as exc:
                    errors.append(f"{label}: {exc}")

            def finish() -> None:
                self.btn_redownload.configure(state="normal")
                self._load_both_from_paths()
                if errors:
                    msg = "Download failed (" + "; ".join(errors) + "). You can browse for local .txt lists."
                    self.var_status.set(msg)
                    messagebox.showwarning("Wordlist Download Issue", msg)
                else:
                    self.var_status.set("EFF wordlists downloaded and ready.")

            self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def _browse_file(self, target_var: tk.StringVar, is_simple: bool) -> None:
        chosen = filedialog.askopenfilename(
            title="Select Wordlist (.txt)",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not chosen:
            return
        target_var.set(chosen)
        self._load_single_list(Path(chosen), is_simple)
        self._refresh_pool_info()
        self._save_settings_now()

    def _load_both_from_paths(self) -> None:
        self._load_single_list(Path(self.var_simple_path.get()), True)
        self._load_single_list(Path(self.var_all_path.get()), False)
        self._refresh_pool_info()

    def _load_single_list(self, path: Path, is_simple: bool) -> None:
        try:
            loaded = parse_wordlist_file(path) if path.is_file() else []
        except OSError:
            loaded = []
        if is_simple:
            self.simple_words_cache = loaded
        else:
            self.all_words_cache = loaded

    def _get_filtered_pool(self, max_word_len: int) -> list[str]:
        if self.var_simple_only.get():
            path = Path(self.var_simple_path.get())
            if not self.simple_words_cache and path.is_file():
                self._load_single_list(path, True)
            base = self.simple_words_cache
        else:
            path = Path(self.var_all_path.get())
            if not self.all_words_cache and path.is_file():
                self._load_single_list(path, False)
            base = self.all_words_cache

        capitalize = self.var_capitalize.get()
        exclude_confused = self.var_exclude_confused.get()

        filtered: list[str] = []
        for w in base:
            if not (MIN_WORD_CHARS <= len(w) <= max_word_len):
                continue
            if exclude_confused:
                rendered = w.capitalize() if capitalize else w
                if any(ch in CONFUSED_CHARS for ch in rendered):
                    continue
            filtered.append(w)
        return filtered

    def _refresh_pool_info(self) -> None:
        try:
            max_wl = int(self.var_max_word_len.get())
        except ValueError:
            self.var_pool_info.set("Word pool: enter a valid max word length (>= 3)")
            return
        if max_wl < MIN_WORD_CHARS:
            self.var_pool_info.set(f"Word pool: max word length must be >= {MIN_WORD_CHARS}")
            return

        pool = self._get_filtered_pool(max_wl)
        mode_name = "Simple" if self.var_simple_only.get() else "All"
        excl_tag = ", confused chars excluded" if self.var_exclude_confused.get() else ""
        if not pool:
            self.var_pool_info.set(f"{mode_name} pool: 0 matching words (check file path, max word length, or exclusions)")
        else:
            lengths = [len(w) for w in pool]
            self.var_pool_info.set(
                f"{mode_name} pool: {len(pool):,} words (lengths {min(lengths)}–{max(lengths)}{excl_tag})"
            )

    # --- Validation & Generation Logic ---

    @staticmethod
    def _parse_int(var: tk.StringVar, name: str) -> int:
        try:
            return int(var.get().strip())
        except ValueError as exc:
            raise ValueError(f"'{name}' must be a whole number.") from exc

    def _validate_and_read_config(self) -> dict:
        min_words = self._parse_int(self.var_min_words, "Min words")
        max_words = self._parse_int(self.var_max_words, "Max words")
        max_word_len = self._parse_int(self.var_max_word_len, "Max word length")
        min_pass_len = self._parse_int(self.var_min_pass_len, "Min password length")
        max_pass_len = self._parse_int(self.var_max_pass_len, "Max password length")
        gen_count = self._parse_int(self.var_gen_count, "Generate count")

        if min_words < 1 or max_words < min_words:
            raise ValueError("Ensure 1 <= Min words <= Max words.")
        if max_word_len < MIN_WORD_CHARS:
            raise ValueError(f"Max word length must be at least {MIN_WORD_CHARS}.")
        if min_pass_len < 1 or max_pass_len < min_pass_len:
            raise ValueError("Ensure 1 <= Min password length <= Max password length.")
        if gen_count < 1:
            raise ValueError("Generate count must be at least 1.")

        exclude_confused = self.var_exclude_confused.get()

        active_path = Path(self.var_simple_path.get() if self.var_simple_only.get() else self.var_all_path.get())
        if not active_path.is_file():
            raise ValueError(f"Wordlist file not found:\n{active_path}")
        self._load_single_list(active_path, self.var_simple_only.get())
        pool = self._get_filtered_pool(max_word_len)
        self._refresh_pool_info()
        if not pool:
            raise ValueError(
                f"No words of length {MIN_WORD_CHARS}–{max_word_len} remain after current filters."
            )

        use_sep = self.var_use_sep.get()
        raw_sep = self.var_sep_chars.get() if use_sep else ""
        sep_pool = list(dict.fromkeys(raw_sep)) if raw_sep else []
        if exclude_confused and sep_pool:
            sep_pool = [ch for ch in sep_pool if ch not in CONFUSED_CHARS]
            if not sep_pool:
                raise ValueError(
                    "No separator characters remain after excluding easily confused characters "
                    "(change Separator char(s) or leave it blank for no separator)."
                )
        vary_sep = use_sep and self.var_vary_sep_per_word.get() and len(sep_pool) > 1

        use_num = self.var_use_num.get()
        digit_pool = "".join(d for d in "0123456789" if not (exclude_confused and d in CONFUSED_CHARS))
        num_min = self._parse_int(self.var_num_min_digits, "Min digits") if use_num else 0
        num_max = self._parse_int(self.var_num_max_digits, "Max digits") if use_num else 0
        if use_num and (num_min < 1 or num_max < num_min):
            raise ValueError("Ensure 1 <= Min digits <= Max digits.")

        use_spec = self.var_use_spec.get()
        spec_min = self._parse_int(self.var_spec_min_chars, "Min special chars") if use_spec else 0
        spec_max = self._parse_int(self.var_spec_max_chars, "Max special chars") if use_spec else 0
        spec_allowed = list(dict.fromkeys(self.var_spec_allowed.get())) if use_spec else []
        if use_spec:
            if not spec_allowed:
                raise ValueError("'Allowed chars' cannot be empty when 'Include special character' is checked.")
            if exclude_confused:
                spec_allowed = [ch for ch in spec_allowed if ch not in CONFUSED_CHARS]
                if not spec_allowed:
                    raise ValueError(
                        "No allowed special characters remain after excluding easily confused characters."
                    )
            if spec_min < 1 or spec_max < spec_min:
                raise ValueError("Ensure 1 <= Min special chars <= Max special chars.")

        return {
            "pool": pool,
            "min_words": min_words,
            "max_words": max_words,
            "max_word_len": max_word_len,
            "min_pass_len": min_pass_len,
            "max_pass_len": max_pass_len,
            "capitalize": self.var_capitalize.get(),
            "exclude_confused": exclude_confused,
            "sep_pool": sep_pool,
            "vary_sep": vary_sep,
            "use_num": use_num,
            "digit_pool": digit_pool,
            "num_placement": self.var_num_placement.get(),
            "num_min": num_min,
            "num_max": num_max,
            "use_spec": use_spec,
            "spec_placement": self.var_spec_placement.get(),
            "spec_min": spec_min,
            "spec_max": spec_max,
            "spec_allowed": spec_allowed,
            "gen_count": gen_count,
        }

    def _build_feasibility_data(self, cfg: dict):
        words_by_len: dict[int, list[str]] = {}
        for w in cfg["pool"]:
            words_by_len.setdefault(len(w), []).append(w)

        lengths = sorted(words_by_len.keys())
        max_w = cfg["max_words"]

        dp: list[dict[int, int]] = [{0: 1}]
        for k in range(1, max_w + 1):
            prev = dp[k - 1]
            curr: dict[int, int] = {}
            for s, cnt in prev.items():
                for ln in lengths:
                    ns = s + ln
                    curr[ns] = curr.get(ns, 0) + cnt * len(words_by_len[ln])
            dp.append(curr)

        sep_len = 1 if cfg["sep_pool"] else 0
        num_lens = range(cfg["num_min"], cfg["num_max"] + 1) if cfg["use_num"] else [0]
        spec_lens = range(cfg["spec_min"], cfg["spec_max"] + 1) if cfg["use_spec"] else [0]

        feasible_by_w: dict[int, list[tuple[int, int, list[int]]]] = {}
        global_min = None
        global_max = None

        for w in range(cfg["min_words"], cfg["max_words"] + 1):
            total_sep = (w - 1) * sep_len
            possible_word_sums = dp[w]
            if not possible_word_sums:
                continue
            min_ws = min(possible_word_sums)
            max_ws = max(possible_word_sums)

            for nl in num_lens:
                for sl in spec_lens:
                    extra = total_sep + nl + sl
                    lo = min_ws + extra
                    hi = max_ws + extra
                    global_min = lo if global_min is None else min(global_min, lo)
                    global_max = hi if global_max is None else max(global_max, hi)

                    valid_ws = [
                        ws for ws in possible_word_sums if cfg["min_pass_len"] <= ws + extra <= cfg["max_pass_len"]
                    ]
                    if valid_ws:
                        feasible_by_w.setdefault(w, []).append((nl, sl, valid_ws))

        return words_by_len, dp, feasible_by_w, global_min, global_max

    def _sample_single_passphrase(self, cfg: dict, words_by_len: dict[int, list[str]], dp, feasible_by_w) -> tuple[str, float]:
        feasible_ws = list(feasible_by_w.keys())
        w = secrets.choice(feasible_ws)
        pool = cfg["pool"]

        chosen_words: list[str] | None = None
        chosen_nl = 0
        chosen_sl = 0
        sep_len = 1 if cfg["sep_pool"] else 0
        total_sep = (w - 1) * sep_len

        num_choices = list(range(cfg["num_min"], cfg["num_max"] + 1)) if cfg["use_num"] else [0]
        spec_choices = list(range(cfg["spec_min"], cfg["spec_max"] + 1)) if cfg["use_spec"] else [0]

        for _ in range(150):
            nl = secrets.choice(num_choices)
            sl = secrets.choice(spec_choices)
            candidate_words = [secrets.choice(pool) for _ in range(w)]
            total_len = sum(len(x) for x in candidate_words) + total_sep + nl + sl
            if cfg["min_pass_len"] <= total_len <= cfg["max_pass_len"]:
                chosen_words = candidate_words
                chosen_nl = nl
                chosen_sl = sl
                break

        if chosen_words is None:
            configs_for_w = feasible_by_w[w]
            weighted_targets: list[tuple[int, int, int, int]] = []
            total_weight = 0
            for nl, sl, valid_ws in configs_for_w:
                for ws in valid_ws:
                    weight = dp[w][ws]
                    weighted_targets.append((nl, sl, ws, weight))
                    total_weight += weight

            r = secrets.randbelow(total_weight)
            acc = 0
            target_ws = 0
            for nl, sl, ws, weight in weighted_targets:
                acc += weight
                if r < acc:
                    chosen_nl, chosen_sl, target_ws = nl, sl, ws
                    break

            chosen_words = []
            rem_sum = target_ws
            lengths = sorted(words_by_len.keys())
            for k in range(w, 0, -1):
                step_choices: list[tuple[int, int]] = []
                step_total = 0
                for ln in lengths:
                    prev_sum = rem_sum - ln
                    if prev_sum in dp[k - 1]:
                        wt = dp[k - 1][prev_sum] * len(words_by_len[ln])
                        step_choices.append((ln, wt))
                        step_total += wt
                pick = secrets.randbelow(step_total)
                s_acc = 0
                picked_ln = lengths[0]
                for ln, wt in step_choices:
                    s_acc += wt
                    if pick < s_acc:
                        picked_ln = ln
                        break
                chosen_words.append(secrets.choice(words_by_len[picked_ln]))
                rem_sum -= picked_ln

        if cfg["capitalize"]:
            chosen_words = [word.capitalize() for word in chosen_words]

        slots_before: list[list[str]] = [[] for _ in range(w)]
        slots_after: list[list[str]] = [[] for _ in range(w)]

        if chosen_nl > 0:
            num_token = "".join(secrets.choice(cfg["digit_pool"]) for _ in range(chosen_nl))
            if cfg["num_placement"] == "end":
                slots_after[w - 1].append(num_token)
            else:
                idx = secrets.randbelow(w)
                if secrets.randbelow(2) == 0:
                    slots_before[idx].append(num_token)
                else:
                    slots_after[idx].append(num_token)

        if chosen_sl > 0:
            spec_token = "".join(secrets.choice(cfg["spec_allowed"]) for _ in range(chosen_sl))
            if cfg["spec_placement"] == "end":
                slots_after[w - 1].append(spec_token)
            else:
                idx = secrets.randbelow(w)
                if secrets.randbelow(2) == 0:
                    slots_before[idx].append(spec_token)
                else:
                    slots_after[idx].append(spec_token)

        rendered_words: list[str] = []
        for i in range(w):
            if len(slots_before[i]) > 1 and secrets.randbelow(2) == 1:
                slots_before[i].reverse()
            if len(slots_after[i]) > 1 and secrets.randbelow(2) == 1:
                slots_after[i].reverse()
            rendered_words.append("".join(slots_before[i]) + chosen_words[i] + "".join(slots_after[i]))

        sep_pool = cfg["sep_pool"]
        if not sep_pool or w == 1:
            passphrase = "".join(rendered_words)
        elif cfg["vary_sep"]:
            parts = [rendered_words[0]]
            for rw in rendered_words[1:]:
                parts.append(secrets.choice(sep_pool))
                parts.append(rw)
            passphrase = "".join(parts)
        else:
            chosen_sep = secrets.choice(sep_pool)
            passphrase = chosen_sep.join(rendered_words)

        entropy_bits = self._estimate_entropy_bits(cfg, w, chosen_nl, chosen_sl, len(feasible_ws))
        return passphrase, entropy_bits

    @staticmethod
    def _estimate_entropy_bits(cfg: dict, w: int, nl: int, sl: int, feasible_w_count: int) -> float:
        bits = w * math.log2(len(cfg["pool"]))
        if feasible_w_count > 1:
            bits += math.log2(feasible_w_count)

        if nl > 0:
            d_len = len(cfg["digit_pool"])
            total_nums = sum(d_len**d for d in range(cfg["num_min"], cfg["num_max"] + 1))
            if total_nums > 1:
                bits += math.log2(total_nums)
            if cfg["num_placement"] == "random":
                bits += math.log2(2 * w)

        if sl > 0:
            s_len = len(cfg["spec_allowed"])
            total_specs = sum(s_len**c for c in range(cfg["spec_min"], cfg["spec_max"] + 1))
            if total_specs > 1:
                bits += math.log2(total_specs)
            if cfg["spec_placement"] == "random":
                bits += math.log2(2 * w)

        if cfg["sep_pool"] and len(cfg["sep_pool"]) > 1 and w > 1:
            if cfg["vary_sep"]:
                bits += (w - 1) * math.log2(len(cfg["sep_pool"]))
            else:
                bits += math.log2(len(cfg["sep_pool"]))

        return bits

    def generate_passphrases(self) -> None:
        self._save_settings_now()
        try:
            cfg = self._validate_and_read_config()
        except ValueError as exc:
            messagebox.showwarning("Invalid Settings", str(exc))
            self.var_status.set(f"Warning: {exc}")
            return

        words_by_len, dp, feasible_by_w, g_min, g_max = self._build_feasibility_data(cfg)

        if not feasible_by_w:
            if g_min is None or g_max is None:
                msg = "No passphrases can be formed from the current wordlist and word count."
            else:
                msg = (
                    f"Impossible length constraints!\n\n"
                    f"With your current word count, word lengths, separator, number, and special character settings, "
                    f"possible passphrase lengths range from {g_min} to {g_max} characters.\n\n"
                    f"This cannot fall within your target length of {cfg['min_pass_len']}–{cfg['max_pass_len']} characters."
                )
            messagebox.showwarning("Impossible Constraints", msg)
            self.var_status.set("Impossible constraints: adjust word count or min/max password length.")
            return

        results: list[tuple[str, float]] = []
        for _ in range(cfg["gen_count"]):
            results.append(self._sample_single_passphrase(cfg, words_by_len, dp, feasible_by_w))

        self._render_results(results)
        self.var_status.set(
            f"Generated {len(results)} passphrases (pool: {len(cfg['pool']):,} words, "
            f"word counts: {min(feasible_by_w)}–{max(feasible_by_w)})."
        )

    def _render_results(self, results: list[tuple[str, float]]) -> None:
        for child in self.results_inner.winfo_children():
            child.destroy()

        self.generated_passphrases = [p for p, _ in results]

        for idx, (passphrase, bits) in enumerate(results, start=1):
            row = ttk.Frame(self.results_inner, padding=(2, 3))
            row.pack(fill="x", expand=True)
            row.columnconfigure(1, weight=1)

            ttk.Label(row, text=f"{idx:>2}.", width=4, anchor="e").grid(row=0, column=0, padx=(0, 6))

            ent = ttk.Entry(row, font=("Courier New", 11))
            ent.insert(0, passphrase)
            ent.configure(state="readonly")
            ent.grid(row=0, column=1, sticky="ew", padx=(0, 8))

            strength = self._strength_label(bits)
            meta = f"{len(passphrase):>2} chars | ~{bits:.0f} bits ({strength})"
            ttk.Label(row, text=meta, width=26, anchor="w").grid(row=0, column=2, padx=(0, 8))

            btn = ttk.Button(row, text="Copy", width=8)
            btn.configure(command=lambda p=passphrase, b=btn: self._copy_one(p, b))
            btn.grid(row=0, column=3)

        self.canvas.yview_moveto(0)

    @staticmethod
    def _strength_label(bits: float) -> str:
        if bits < 40:
            return "Weak"
        if bits < 60:
            return "Moderate"
        if bits < 80:
            return "Strong"
        return "Very Strong"

    def _copy_one(self, text: str, btn: ttk.Button) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()
        btn.configure(text="Copied!")
        self.root.after(1200, lambda: btn.configure(text="Copy") if btn.winfo_exists() else None)
        self.var_status.set("Copied passphrase to clipboard.")

    def copy_all(self) -> None:
        if not self.generated_passphrases:
            self.var_status.set("Nothing to copy yet. Generate passphrases first.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(self.generated_passphrases))
        self.root.update()
        self.var_status.set(f"Copied all {len(self.generated_passphrases)} passphrases to clipboard.")


def main() -> None:
    root = tk.Tk()
    app = PassphraseGeneratorApp(root)
    app.root.mainloop()


if __name__ == "__main__":
    main()