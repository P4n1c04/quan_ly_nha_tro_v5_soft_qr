import csv
import json
import os
import sqlite3
import threading
import webbrowser
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from pdf_invoice import export_invoice_pdf
from qr_pay import COMMON_BANKS, build_vietqr_url, clean_transfer_note, fetch_vietqr_banks

APP_TITLE = "Quản Lý Nhà Trọ"
DB_NAME = os.environ.get("NHATRO_DB", "nhatro.db")

ctk.set_appearance_mode("light")
ctk.set_default_color_theme("blue")

# Soft & friendly visual system
BG = "#F7F9FC"
SURFACE = "#FFFFFF"
SURFACE_HOVER = "#F8FBFF"
BORDER = "#E6EBF2"
BORDER_HOVER = "#C9D8FF"
TEXT = "#17243A"
MUTED = "#718096"
PRIMARY = "#4F7DF3"
PRIMARY_HOVER = "#3E6BE0"
PRIMARY_SOFT = "#EEF3FF"
GREEN = "#2E9B70"
ORANGE = "#C88724"
RED = "#D95C5C"


def money(value):
    try:
        return f"{float(value):,.0f} đ".replace(",", ".")
    except Exception:
        return "0 đ"


def num(text, default=0.0):
    try:
        s = str(text).strip().lower().replace("đ", "").replace(" ", "")
        if "," in s and "." not in s:
            parts = s.split(",")
            s = ".".join(parts) if len(parts[-1]) <= 2 else "".join(parts)
        elif "," in s and "." in s:
            s = s.replace(",", "")
        return float(s) if s else default
    except Exception:
        return default


def current_month():
    return datetime.now().strftime("%Y-%m")


class Database:
    def __init__(self):
        base = os.path.dirname(os.path.abspath(__file__))
        self.path = os.path.join(base, DB_NAME)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.create_schema()
        self.seed_settings()
        self.migrate_legacy_costs()
    def execute(self, sql, params=()):
        cur = self.conn.execute(sql, params)
        self.conn.commit()
        return cur

    def query(self, sql, params=()):
        return self.conn.execute(sql, params).fetchall()

    def one(self, sql, params=()):
        return self.conn.execute(sql, params).fetchone()

    def table_exists(self, name):
        return bool(self.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)))

    def column_names(self, table):
        if not self.table_exists(table):
            return []
        return [r["name"] for r in self.query(f"PRAGMA table_info({table})")]

    def ensure_column(self, table, column, declaration):
        if column not in self.column_names(table):
            self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
            self.conn.commit()

    def create_schema(self):
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS buildings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                address TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        self.conn.commit()

        default_building = self.one("SELECT id FROM buildings ORDER BY id LIMIT 1")
        if not default_building:
            self.execute("INSERT INTO buildings(name,address,note) VALUES(?,?,?)", ("Dãy mặc định", "", ""))
        default_building_id = self.one("SELECT id FROM buildings ORDER BY id LIMIT 1")["id"]

        # Upgrade v1 rooms table to multi-building structure and allow duplicate room numbers across buildings.
        if self.table_exists("rooms") and "building_id" not in self.column_names("rooms"):
            self.conn.execute("PRAGMA foreign_keys = OFF")
            self.conn.executescript(
                """
                CREATE TABLE rooms_v2 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    building_id INTEGER NOT NULL,
                    room_code TEXT NOT NULL,
                    room_name TEXT NOT NULL DEFAULT '',
                    rent REAL NOT NULL DEFAULT 0,
                    electricity_rate REAL NOT NULL DEFAULT 0,
                    water_rate REAL NOT NULL DEFAULT 0,
                    service_fee REAL NOT NULL DEFAULT 0,
                    trash_fee REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'Trống',
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(building_id) REFERENCES buildings(id) ON DELETE RESTRICT,
                    UNIQUE(building_id, room_code)
                );
                """
            )
            self.conn.execute(
                """INSERT INTO rooms_v2(id,building_id,room_code,room_name,rent,electricity_rate,water_rate,
                   service_fee,trash_fee,status,note,created_at)
                   SELECT id,?,room_code,room_name,rent,electricity_rate,water_rate,service_fee,trash_fee,status,note,created_at
                   FROM rooms""",
                (default_building_id,),
            )
            self.conn.execute("DROP TABLE rooms")
            self.conn.execute("ALTER TABLE rooms_v2 RENAME TO rooms")
            self.conn.commit()
            self.conn.execute("PRAGMA foreign_keys = ON")

        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                building_id INTEGER NOT NULL,
                room_code TEXT NOT NULL,
                room_name TEXT NOT NULL DEFAULT '',
                rent REAL NOT NULL DEFAULT 0,
                electricity_rate REAL NOT NULL DEFAULT 0,
                water_rate REAL NOT NULL DEFAULT 0,
                service_fee REAL NOT NULL DEFAULT 0,
                trash_fee REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Trống',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(building_id) REFERENCES buildings(id) ON DELETE RESTRICT,
                UNIQUE(building_id, room_code)
            );

            CREATE TABLE IF NOT EXISTS tenants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                full_name TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                cccd TEXT NOT NULL DEFAULT '',
                move_in_date TEXT NOT NULL DEFAULT '',
                move_out_date TEXT NOT NULL DEFAULT '',
                temporary_residence INTEGER NOT NULL DEFAULT 0,
                temporary_absence INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS meter_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                month TEXT NOT NULL,
                electricity_old REAL NOT NULL DEFAULT 0,
                electricity_new REAL NOT NULL DEFAULT 0,
                water_old REAL NOT NULL DEFAULT 0,
                water_new REAL NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(room_id, month),
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS room_costs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                amount REAL NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS extras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                month TEXT NOT NULL,
                description TEXT NOT NULL,
                amount REAL NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                month TEXT NOT NULL,
                rent REAL NOT NULL DEFAULT 0,
                electricity_units REAL NOT NULL DEFAULT 0,
                electricity_rate REAL NOT NULL DEFAULT 0,
                electricity_amount REAL NOT NULL DEFAULT 0,
                water_units REAL NOT NULL DEFAULT 0,
                water_rate REAL NOT NULL DEFAULT 0,
                water_amount REAL NOT NULL DEFAULT 0,
                service_fee REAL NOT NULL DEFAULT 0,
                trash_fee REAL NOT NULL DEFAULT 0,
                recurring_costs_amount REAL NOT NULL DEFAULT 0,
                extras_amount REAL NOT NULL DEFAULT 0,
                cost_items_json TEXT NOT NULL DEFAULT '[]',
                building_name TEXT NOT NULL DEFAULT '',
                room_code TEXT NOT NULL DEFAULT '',
                room_name TEXT NOT NULL DEFAULT '',
                tenant_names TEXT NOT NULL DEFAULT '',
                total REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Chưa thanh toán',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                paid_at TEXT NOT NULL DEFAULT '',
                UNIQUE(room_id, month),
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE CASCADE
            );
            """
        )
        self.conn.commit()

        # Non-destructive upgrades from earlier versions.
        for col, decl in [
            ("recurring_costs_amount", "REAL NOT NULL DEFAULT 0"),
            ("cost_items_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("building_name", "TEXT NOT NULL DEFAULT ''"),
            ("room_code", "TEXT NOT NULL DEFAULT ''"),
            ("room_name", "TEXT NOT NULL DEFAULT ''"),
            ("tenant_names", "TEXT NOT NULL DEFAULT ''"),
        ]:
            self.ensure_column("bills", col, decl)

    def seed_settings(self):
        defaults = {
            "default_electricity_rate": "3500",
            "default_water_rate": "15000",
            "default_service_fee": "50000",
            "default_trash_fee": "30000",
            "property_name": "NHÀ TRỌ CỦA TÔI",
            "owner_phone": "",
            "payment_bank_bin": "",
            "payment_bank_name": "",
            "payment_account_no": "",
            "payment_account_name": "",
            "payment_note_prefix": "TIEN TRO",
            "payment_qr_enabled": "1",
        }
        for k, v in defaults.items():
            self.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))

    def migrate_legacy_costs(self):
        if not self.table_exists("room_costs"):
            return
        for room in self.query("SELECT id,service_fee,trash_fee FROM rooms"):
            count = self.one("SELECT COUNT(*) n FROM room_costs WHERE room_id=?", (room["id"],))["n"]
            if count:
                continue
            if num(room["service_fee"]) > 0:
                self.execute("INSERT INTO room_costs(room_id,name,amount,active,note) VALUES(?,?,?,?,?)",
                             (room["id"], "Dịch vụ", room["service_fee"], 1, "Chuyển từ dữ liệu phiên bản cũ"))
            if num(room["trash_fee"]) > 0:
                self.execute("INSERT INTO room_costs(room_id,name,amount,active,note) VALUES(?,?,?,?,?)",
                             (room["id"], "Rác", room["trash_fee"], 1, "Chuyển từ dữ liệu phiên bản cũ"))

    def get_setting(self, key, default=""):
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key, value):
        self.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )

    def building_options(self):
        return self.query("SELECT * FROM buildings ORDER BY name COLLATE NOCASE")

    def room_options(self):
        return self.query(
            """SELECT r.id,r.room_code,r.room_name,r.building_id,b.name building_name
               FROM rooms r JOIN buildings b ON b.id=r.building_id
               ORDER BY b.name COLLATE NOCASE,r.room_code COLLATE NOCASE"""
        )

    def get_room(self, room_id):
        return self.one(
            """SELECT r.*,b.name building_name,b.address building_address
               FROM rooms r JOIN buildings b ON b.id=r.building_id WHERE r.id=?""",
            (room_id,),
        )

    def get_previous_reading(self, room_id, month):
        return self.one(
            "SELECT * FROM meter_readings WHERE room_id=? AND month < ? ORDER BY month DESC LIMIT 1",
            (room_id, month),
        )

    def recurring_costs(self, room_id, active_only=True):
        sql = "SELECT * FROM room_costs WHERE room_id=?"
        if active_only:
            sql += " AND active=1"
        sql += " ORDER BY name COLLATE NOCASE,id"
        return self.query(sql, (room_id,))

    def extras_for_month(self, room_id, month):
        return self.query("SELECT * FROM extras WHERE room_id=? AND month=? ORDER BY id", (room_id, month))

    def bill_details(self, bill_id):
        return self.one(
            """SELECT b.*,
               COALESCE(NULLIF(b.building_name,''),bl.name) display_building_name,
               COALESCE(NULLIF(b.room_code,''),r.room_code) display_room_code,
               COALESCE(NULLIF(b.room_name,''),r.room_name) display_room_name
               FROM bills b JOIN rooms r ON r.id=b.room_id
               JOIN buildings bl ON bl.id=r.building_id WHERE b.id=?""",
            (bill_id,),
        )

    def building_stats(self):
        return self.query(
            """SELECT b.id,b.name,b.address,
               COUNT(r.id) total,
               SUM(CASE WHEN r.status='Đang thuê' THEN 1 ELSE 0 END) occupied,
               SUM(CASE WHEN r.status='Trống' THEN 1 ELSE 0 END) vacant,
               SUM(CASE WHEN r.status='Bảo trì' THEN 1 ELSE 0 END) maintenance
               FROM buildings b LEFT JOIN rooms r ON r.building_id=b.id
               GROUP BY b.id,b.name,b.address ORDER BY b.name COLLATE NOCASE"""
        )


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.db = Database()
        self.title(APP_TITLE)
        self.geometry("1420x860")
        self.minsize(1180, 720)
        self.configure(fg_color=BG)
        self.nav_buttons = {}
        self._anim_tokens = {}
        self.make_styles()
        self.build_shell()
        try:
            self.attributes("-alpha", 0.0)
            self.after(40, self._fade_in_window)
        except Exception:
            pass
        self.show_dashboard()

    def make_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview", background="white", fieldbackground="white", foreground=TEXT,
            rowheight=38, borderwidth=0, font=("Segoe UI", 10)
        )
        style.configure(
            "Treeview.Heading", background="#F1F5FA", foreground="#52637A", relief="flat",
            font=("Segoe UI Semibold", 10)
        )
        style.map("Treeview", background=[("selected", "#EAF1FF")], foreground=[("selected", "#244A9F")])

    def _fade_in_window(self):
        try:
            alpha = float(self.attributes("-alpha"))
            alpha = min(1.0, alpha + 0.10)
            self.attributes("-alpha", alpha)
            if alpha < 1.0:
                self.after(18, self._fade_in_window)
        except Exception:
            pass
    def build_shell(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        sidebar = ctk.CTkFrame(self, width=242, corner_radius=0, fg_color=SURFACE, border_width=0)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        # subtle divider instead of a heavy dark sidebar
        divider = ctk.CTkFrame(sidebar, width=1, fg_color=BORDER, corner_radius=0)
        divider.place(relx=1.0, rely=0, relheight=1.0, anchor="ne")

        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.pack(fill="x", padx=16, pady=(22, 10))
        icon = ctk.CTkLabel(brand, text="⌂", width=42, height=42, corner_radius=12,
                            fg_color=PRIMARY_SOFT, text_color=PRIMARY,
                            font=ctk.CTkFont(size=24, weight="bold"))
        icon.pack(side="left", padx=(0, 10))
        brand_text = ctk.CTkFrame(brand, fg_color="transparent")
        brand_text.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(brand_text, text="QUẢN LÝ NHÀ TRỌ", font=ctk.CTkFont(size=16, weight="bold"),
                     text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(brand_text, text="Gọn gàng • Dễ dùng", font=ctk.CTkFont(size=10),
                     text_color=MUTED).pack(anchor="w", pady=(2, 0))

        ctk.CTkLabel(sidebar, text="CÔNG VIỆC HẰNG NGÀY", font=ctk.CTkFont(size=10, weight="bold"),
                     text_color="#93A0B3").pack(anchor="w", padx=20, pady=(12, 6))
        easy_items = [
            ("dashboard", "⌂  Trang chủ", self.show_dashboard),
            ("rooms", "▤  Phòng trọ", self.show_rooms),
            ("tenants", "♙  Người thuê", self.show_tenants),
            ("billing", "₫  Tính tiền tháng", self.show_billing),
            ("history", "▧  Hóa đơn / Thu tiền", self.show_history),
        ]
        for key, text, cmd in easy_items:
            b = ctk.CTkButton(
                sidebar, text=text, command=cmd, height=44, anchor="w", corner_radius=12,
                fg_color="transparent", hover_color="#F3F6FB", text_color="#41536B",
                font=ctk.CTkFont(size=13, weight="bold")
            )
            b.pack(fill="x", padx=12, pady=2)
            self.nav_buttons[key] = b

        ctk.CTkLabel(sidebar, text="QUẢN LÝ NÂNG CAO", font=ctk.CTkFont(size=10, weight="bold"),
                     text_color="#93A0B3").pack(anchor="w", padx=20, pady=(18, 6))
        advanced_items = [
            ("buildings", "▥  Khu / Dãy trọ", self.show_buildings),
            ("costs", "＋  Các khoản chi phí", self.show_costs),
            ("settings", "⚙  Cài đặt / QR", self.show_settings),
        ]
        for key, text, cmd in advanced_items:
            b = ctk.CTkButton(
                sidebar, text=text, command=cmd, height=39, anchor="w", corner_radius=11,
                fg_color="transparent", hover_color="#F3F6FB", text_color="#627288",
                font=ctk.CTkFont(size=12, weight="bold")
            )
            b.pack(fill="x", padx=12, pady=2)
            self.nav_buttons[key] = b

        help_card = ctk.CTkFrame(sidebar, fg_color="#F6F8FC", corner_radius=14, border_width=1, border_color=BORDER)
        help_card.pack(side="bottom", fill="x", padx=12, pady=14)
        ctk.CTkLabel(help_card, text="Cần trợ giúp?", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT).pack(anchor="w", padx=12, pady=(11, 2))
        ctk.CTkLabel(help_card, text="Xem hướng dẫn 1 phút", font=ctk.CTkFont(size=10), text_color=MUTED).pack(anchor="w", padx=12)
        ctk.CTkButton(help_card, text="Mở hướng dẫn", command=self.show_quick_help, height=32, corner_radius=10,
                      fg_color=PRIMARY_SOFT, hover_color="#E3EBFF", text_color=PRIMARY,
                      font=ctk.CTkFont(size=11, weight="bold")).pack(fill="x", padx=10, pady=(9, 10))

        self.content = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(1, weight=1)
    def show_quick_help(self):
        win = ctk.CTkToplevel(self)
        win.title("Hướng dẫn sử dụng nhanh")
        win.geometry("650x590")
        win.transient(self)
        win.grab_set()
        ctk.CTkLabel(win, text="Hướng dẫn 1 phút", font=ctk.CTkFont(size=25, weight="bold")).pack(anchor="w", padx=28, pady=(24, 8))
        ctk.CTkLabel(win, text="Chỉ cần nhớ 4 việc dưới đây để sử dụng hằng tháng.", font=ctk.CTkFont(size=13), text_color="#66758A").pack(anchor="w", padx=28, pady=(0, 16))
        steps = [
            ("1", "Khi có phòng mới", "Vào Phòng trọ → Thêm phòng. Sau đó vào Người thuê → Thêm người thuê."),
            ("2", "Cuối tháng ghi điện nước", "Vào Tính tiền tháng → chọn phòng → nhập chỉ số điện mới và nước mới. Chỉ số cũ được lấy tự động."),
            ("3", "Tạo và in hóa đơn", "Bấm Tạo hóa đơn. Sau đó vào Hóa đơn / Thu tiền → chọn hóa đơn → PDF để in hoặc gửi khách."),
            ("4", "Khi khách đã trả tiền", "Vào Hóa đơn / Thu tiền → chọn hóa đơn → bấm Đã thu. Công nợ trên Trang chủ sẽ tự giảm."),
        ]
        for no, title, desc in steps:
            card = self.card(win)
            card.pack(fill="x", padx=28, pady=6)
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=13)
            ctk.CTkLabel(row, text=no, width=38, height=38, corner_radius=19, fg_color="#1677FF", text_color="white", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left", padx=(0, 12))
            txt = ctk.CTkFrame(row, fg_color="transparent")
            txt.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(txt, text=title, font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w")
            ctk.CTkLabel(txt, text=desc, font=ctk.CTkFont(size=11), text_color="#65758A", wraplength=520, justify="left").pack(anchor="w", pady=(3, 0))
        ctk.CTkButton(win, text="Đã hiểu", height=42, command=win.destroy).pack(fill="x", padx=28, pady=(16, 24))

    def select_nav(self, key):
        for k, b in self.nav_buttons.items():
            if k == key:
                b.configure(fg_color=PRIMARY_SOFT, text_color=PRIMARY, hover_color="#E3EBFF")
            else:
                b.configure(fg_color="transparent", text_color="#41536B" if k in {"dashboard","rooms","tenants","billing","history"} else "#627288", hover_color="#F3F6FB")
    def clear_content(self):
        for w in self.content.winfo_children():
            w.destroy()

    def header(self, title, subtitle=""):
        frame = ctk.CTkFrame(self.content, fg_color="transparent")
        frame.grid(row=0, column=0, sticky="ew", padx=30, pady=(22, 8))
        left = ctk.CTkFrame(frame, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text=title, font=ctk.CTkFont(size=27, weight="bold"), text_color=TEXT).pack(anchor="w")
        if subtitle:
            ctk.CTkLabel(left, text=subtitle, font=ctk.CTkFont(size=12), text_color=MUTED).pack(anchor="w", pady=(3, 0))
        month_text = datetime.now().strftime("%m/%Y")
        ctk.CTkLabel(frame, text=f"Tháng {month_text}", height=34, corner_radius=17, fg_color=SURFACE,
                     text_color="#60728A", font=ctk.CTkFont(size=11, weight="bold"), width=104).pack(side="right", pady=4)
        return frame
    def card(self, parent, **kwargs):
        return ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=16, border_width=1, border_color=BORDER, **kwargs)

    @staticmethod
    def _hex_mix(a, b, t):
        a = a.lstrip("#"); b = b.lstrip("#")
        av = tuple(int(a[i:i+2], 16) for i in (0, 2, 4))
        bv = tuple(int(b[i:i+2], 16) for i in (0, 2, 4))
        cv = tuple(round(av[i] + (bv[i] - av[i]) * t) for i in range(3))
        return "#%02X%02X%02X" % cv

    def _animate_card(self, widget, target_bg, target_border, duration=120):
        token = object()
        self._anim_tokens[id(widget)] = token
        try:
            current_bg = widget.cget("fg_color")
            if isinstance(current_bg, (tuple, list)): current_bg = current_bg[0]
            current_border = widget.cget("border_color")
            if isinstance(current_border, (tuple, list)): current_border = current_border[0]
        except Exception:
            current_bg, current_border = SURFACE, BORDER
        steps = 7
        def tick(i=1):
            if self._anim_tokens.get(id(widget)) is not token or not widget.winfo_exists():
                return
            t = i / steps
            try:
                widget.configure(
                    fg_color=self._hex_mix(current_bg, target_bg, t),
                    border_color=self._hex_mix(current_border, target_border, t),
                )
            except Exception:
                return
            if i < steps:
                self.after(max(10, duration // steps), lambda: tick(i + 1))
        tick()

    def soft_hover(self, card, command=None):
        def inside():
            try:
                x, y = self.winfo_pointerxy()
                left, top = card.winfo_rootx(), card.winfo_rooty()
                return left <= x <= left + card.winfo_width() and top <= y <= top + card.winfo_height()
            except Exception:
                return False
        def enter(_event=None):
            self._animate_card(card, SURFACE_HOVER, BORDER_HOVER)
            try: card.configure(cursor="hand2")
            except Exception: pass
        def leave(_event=None):
            self.after(25, lambda: None if inside() else self._animate_card(card, SURFACE, BORDER))
        def click(_event=None):
            if command:
                command()
        def bind_recursive(w):
            w.bind("<Enter>", enter, add="+")
            w.bind("<Leave>", leave, add="+")
            if command:
                w.bind("<Button-1>", click, add="+")
                try: w.configure(cursor="hand2")
                except Exception: pass
            for child in w.winfo_children():
                bind_recursive(child)
        bind_recursive(card)

    def animate_number(self, label, final_value, formatter=str, duration=360):
        try: final_value = float(final_value)
        except Exception: return
        steps = 18
        def tick(i=0):
            if not label.winfo_exists(): return
            ratio = min(1.0, i / steps)
            eased = 1 - (1 - ratio) ** 3
            label.configure(text=formatter(final_value * eased))
            if i < steps:
                self.after(max(14, duration // steps), lambda: tick(i + 1))
        tick()

    def animate_progress(self, progress, target, duration=420):
        target = max(0.0, min(1.0, float(target or 0)))
        steps = 20
        def tick(i=0):
            if not progress.winfo_exists(): return
            ratio = min(1.0, i / steps)
            eased = 1 - (1 - ratio) ** 3
            progress.set(target * eased)
            if i < steps:
                self.after(max(14, duration // steps), lambda: tick(i + 1))
        progress.set(0)
        tick()
    def tree(self, parent, columns, widths=None):
        wrap = ctk.CTkFrame(parent, fg_color="white", corner_radius=10)
        wrap.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        tree = ttk.Treeview(wrap, columns=[c[0] for c in columns], show="headings", selectmode="browse")
        for i, (key, title) in enumerate(columns):
            tree.heading(key, text=title)
            tree.column(key, width=(widths[i] if widths else 120), anchor="w")
        y = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        x = ttk.Scrollbar(wrap, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        tree.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")
        wrap.grid_rowconfigure(0, weight=1)
        wrap.grid_columnconfigure(0, weight=1)
        return tree

    def room_label_map(self):
        rows = self.db.room_options()
        return {f'{r["building_name"]} / {r["room_code"]} - {r["room_name"]}': r["id"] for r in rows}

    # ---------------- Dashboard ----------------
    def show_dashboard(self):
        self.select_nav("dashboard")
        self.clear_content()
        self.header("Trang chủ", "Mọi việc quan trọng trong tháng được gom vào một màn hình")
        body = ctk.CTkScrollableFrame(self.content, fg_color="transparent", corner_radius=0)
        body.grid(row=1, column=0, sticky="nsew", padx=30, pady=(4, 24))

        # Friendly quick actions: large, predictable targets for low-tech users.
        section_head = ctk.CTkFrame(body, fg_color="transparent")
        section_head.pack(fill="x", pady=(2, 9))
        ctk.CTkLabel(section_head, text="Bạn muốn làm gì?", font=ctk.CTkFont(size=18, weight="bold"), text_color=TEXT).pack(side="left")
        ctk.CTkLabel(section_head, text="Chọn một việc để bắt đầu", font=ctk.CTkFont(size=11), text_color=MUTED).pack(side="right")

        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.pack(fill="x")
        for i in range(4):
            actions.grid_columnconfigure(i, weight=1, uniform="dashboard_actions")
        action_data = [
            ("＋", "Thêm phòng", "Tạo một phòng trọ mới", "#EEF3FF", PRIMARY, self.room_dialog),
            ("♙", "Thêm người thuê", "Ghi nhận khách mới vào ở", "#ECF9F3", GREEN, self.tenant_dialog),
            ("₫", "Tính tiền tháng", "Nhập điện nước và lên hóa đơn", "#FFF6E8", ORANGE, self.show_billing),
            ("▧", "In / Thu hóa đơn", "Xuất PDF, QR và đánh dấu đã thu", "#F4F0FF", "#7A5AC8", self.show_history),
        ]
        for i, (icon, title, note, bubble_bg, accent, cmd) in enumerate(action_data):
            c = self.card(actions, height=128)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 7, 0 if i == 3 else 7), pady=2)
            c.grid_propagate(False)
            inner = ctk.CTkFrame(c, fg_color="transparent")
            inner.pack(fill="both", expand=True, padx=16, pady=15)
            bubble = ctk.CTkLabel(inner, text=icon, width=44, height=44, corner_radius=14,
                                  fg_color=bubble_bg, text_color=accent,
                                  font=ctk.CTkFont(size=25, weight="bold"))
            bubble.pack(anchor="w")
            ctk.CTkLabel(inner, text=title, font=ctk.CTkFont(size=14, weight="bold"), text_color=TEXT).pack(anchor="w", pady=(8, 2))
            ctk.CTkLabel(inner, text=note, font=ctk.CTkFont(size=10), text_color=MUTED, wraplength=215, justify="left").pack(anchor="w")
            self.soft_hover(c, cmd)

        total_rooms = self.db.one("SELECT COUNT(*) n FROM rooms")["n"]
        occupied = self.db.one("SELECT COUNT(*) n FROM rooms WHERE status='Đang thuê'")["n"]
        vacant = self.db.one("SELECT COUNT(*) n FROM rooms WHERE status='Trống'")["n"]
        debt = self.db.one("SELECT COALESCE(SUM(total),0) s FROM bills WHERE status!='Đã thanh toán'")["s"]
        missing_bill = self.db.one("""SELECT COUNT(*) n FROM rooms r
            WHERE r.status='Đang thuê' AND NOT EXISTS (
              SELECT 1 FROM bills b WHERE b.room_id=r.id AND b.month=?
            )""", (current_month(),))["n"]
        unpaid_count = self.db.one("SELECT COUNT(*) n FROM bills WHERE status!='Đã thanh toán'")["n"]
        temp_missing = self.db.one("SELECT COUNT(*) n FROM tenants WHERE active=1 AND temporary_residence=0")["n"]

        ctk.CTkLabel(body, text="Cần chú ý", font=ctk.CTkFont(size=18, weight="bold"), text_color=TEXT).pack(anchor="w", pady=(22, 9))
        todo = ctk.CTkFrame(body, fg_color="transparent")
        todo.pack(fill="x")
        for i in range(3): todo.grid_columnconfigure(i, weight=1, uniform="todo")
        todo_data = [
            (missing_bill, "Chưa tạo hóa đơn", "phòng đang ở trong tháng này", self.show_billing, ORANGE if missing_bill else GREEN, "!") ,
            (unpaid_count, "Chưa thu tiền", "hóa đơn đang còn công nợ", self.show_history, RED if unpaid_count else GREEN, "₫"),
            (temp_missing, "Chưa tạm trú", "người thuê cần kiểm tra", self.show_tenants, ORANGE if temp_missing else GREEN, "i"),
        ]
        for i, (count, title, note, cmd, accent, icon) in enumerate(todo_data):
            c = self.card(todo, height=82)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 7, 0 if i == 2 else 7), pady=2)
            c.grid_propagate(False)
            row = ctk.CTkFrame(c, fg_color="transparent")
            row.pack(fill="both", expand=True, padx=14, pady=12)
            ctk.CTkLabel(row, text=icon, width=34, height=34, corner_radius=12, fg_color="#F5F7FB",
                         text_color=accent, font=ctk.CTkFont(size=16, weight="bold")).pack(side="left", padx=(0, 10))
            txt = ctk.CTkFrame(row, fg_color="transparent")
            txt.pack(side="left", fill="x", expand=True)
            top_line = ctk.CTkFrame(txt, fg_color="transparent")
            top_line.pack(fill="x")
            count_label = ctk.CTkLabel(top_line, text=str(count), font=ctk.CTkFont(size=18, weight="bold"), text_color=accent)
            count_label.pack(side="left")
            ctk.CTkLabel(top_line, text=f"  {title}", font=ctk.CTkFont(size=11, weight="bold"), text_color="#43536A").pack(side="left")
            ctk.CTkLabel(txt, text=note, font=ctk.CTkFont(size=9), text_color=MUTED).pack(anchor="w", pady=(2, 0))
            ctk.CTkButton(row, text="Xem", width=54, height=30, corner_radius=10, command=cmd,
                          fg_color="#F2F5FA", hover_color="#E8EEF7", text_color="#52637A").pack(side="right")

        # Soft metric cards with a gentle count-up animation.
        summary = ctk.CTkFrame(body, fg_color="transparent")
        summary.pack(fill="x", pady=(18, 0))
        for i in range(4): summary.grid_columnconfigure(i, weight=1, uniform="metrics")
        metrics = [
            ("Tổng phòng", total_rooms, f"{len(self.db.building_options())} khu / dãy", PRIMARY, False),
            ("Đang có khách", occupied, f"Còn trống {vacant} phòng", GREEN, False),
            ("Phòng trống", vacant, "Có thể cho thuê ngay", ORANGE if vacant else GREEN, False),
            ("Tiền chưa thu", debt, "Tổng công nợ hiện tại", RED if debt else GREEN, True),
        ]
        for i, (label, value, note, accent, as_money) in enumerate(metrics):
            c = self.card(summary, height=112)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 7, 0 if i == 3 else 7), pady=2)
            c.grid_propagate(False)
            accent_line = ctk.CTkFrame(c, width=4, height=54, corner_radius=2, fg_color=accent)
            accent_line.place(x=0, rely=0.5, anchor="w")
            ctk.CTkLabel(c, text=label, font=ctk.CTkFont(size=10, weight="bold"), text_color=MUTED).pack(anchor="w", padx=17, pady=(14, 3))
            value_label = ctk.CTkLabel(c, text="0 đ" if as_money else "0", font=ctk.CTkFont(size=22, weight="bold"), text_color=TEXT)
            value_label.pack(anchor="w", padx=17)
            ctk.CTkLabel(c, text=note, font=ctk.CTkFont(size=9), text_color="#92A0B2").pack(anchor="w", padx=17, pady=(4, 12))
            if as_money:
                self.after(80 + i * 30, lambda lbl=value_label, val=value: self.animate_number(lbl, val, lambda v: money(round(v))))
            else:
                self.after(80 + i * 30, lambda lbl=value_label, val=value: self.animate_number(lbl, val, lambda v: str(int(round(v)))))

        building_head = ctk.CTkFrame(body, fg_color="transparent")
        building_head.pack(fill="x", pady=(22, 8))
        ctk.CTkLabel(building_head, text="Tình trạng các khu trọ", font=ctk.CTkFont(size=18, weight="bold"), text_color=TEXT).pack(side="left")
        ctk.CTkLabel(building_head, text="Nhìn nhanh khu nào còn phòng", font=ctk.CTkFont(size=10), text_color=MUTED).pack(side="right")
        stats_wrap = ctk.CTkFrame(body, fg_color="transparent")
        stats_wrap.pack(fill="x")
        stats = self.db.building_stats()
        stat_columns = min(3, max(1, len(stats)))
        for i in range(stat_columns): stats_wrap.grid_columnconfigure(i, weight=1, uniform="building_stats")
        for idx, r in enumerate(stats):
            total = int(r["total"] or 0); occ = int(r["occupied"] or 0); vac = int(r["vacant"] or 0); maint = int(r["maintenance"] or 0)
            rentable = max(total - maint, 0)
            if total == 0:
                state, accent, big, chip_bg = "CHƯA CÓ PHÒNG", MUTED, "0 phòng", "#F1F4F8"
            elif rentable > 0 and occ >= rentable and vac == 0:
                state, accent, big, chip_bg = "ĐÃ KÍN", GREEN, "Đầy phòng", "#EAF8F2"
            elif vac > 0:
                state, accent, big, chip_bg = "CÒN PHÒNG", ORANGE, f"{vac} phòng trống", "#FFF6E8"
            else:
                state, accent, big, chip_bg = "BẢO TRÌ", MUTED, "Đang bảo trì", "#F1F4F8"
            c = self.card(stats_wrap, height=150)
            c.grid(row=idx // stat_columns, column=idx % stat_columns, sticky="nsew", padx=7, pady=7)
            c.grid_propagate(False)
            top = ctk.CTkFrame(c, fg_color="transparent")
            top.pack(fill="x", padx=16, pady=(14, 0))
            ctk.CTkLabel(top, text=r["name"], font=ctk.CTkFont(size=14, weight="bold"), text_color=TEXT).pack(side="left")
            ctk.CTkLabel(top, text=state, height=24, width=82, corner_radius=12, fg_color=chip_bg, text_color=accent,
                         font=ctk.CTkFont(size=9, weight="bold")).pack(side="right")
            ctk.CTkLabel(c, text=big, font=ctk.CTkFont(size=21, weight="bold"), text_color=accent).pack(anchor="w", padx=16, pady=(10, 2))
            ctk.CTkLabel(c, text=f"Đang ở {occ}   •   Trống {vac}   •   Bảo trì {maint}", font=ctk.CTkFont(size=9), text_color=MUTED).pack(anchor="w", padx=16)
            progress = ctk.CTkProgressBar(c, height=7, corner_radius=4, progress_color=accent, fg_color="#EDF1F6")
            progress.pack(fill="x", padx=16, pady=(12, 14))
            target = (occ / rentable) if rentable else 0
            self.after(120 + idx * 45, lambda p=progress, t=target: self.animate_progress(p, t))
            self.soft_hover(c)

        section = self.card(body)
        section.pack(fill="both", expand=True, pady=(18, 0))
        top = ctk.CTkFrame(section, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=14)
        ctk.CTkLabel(top, text="Hóa đơn gần đây", font=ctk.CTkFont(size=15, weight="bold"), text_color=TEXT).pack(side="left")
        ctk.CTkButton(top, text="Xem tất cả", width=96, height=32, corner_radius=10, command=self.show_history,
                      fg_color=PRIMARY_SOFT, hover_color="#E3EBFF", text_color=PRIMARY).pack(side="right")
        tree = self.tree(section, [("month", "Tháng"), ("building", "Dãy"), ("room", "Phòng"), ("total", "Tổng tiền"), ("status", "Trạng thái")], [90, 150, 150, 150, 140])
        rows = self.db.query("""SELECT b.id,b.month,b.total,b.status,
               COALESCE(NULLIF(b.building_name,''),bl.name) building,
               COALESCE(NULLIF(b.room_code,''),r.room_code) code,
               COALESCE(NULLIF(b.room_name,''),r.room_name) rname
               FROM bills b JOIN rooms r ON r.id=b.room_id JOIN buildings bl ON bl.id=r.building_id
               ORDER BY b.month DESC,b.id DESC LIMIT 10""")
        for r in rows:
            status = "Đã thu" if r["status"] == "Đã thanh toán" else "Chưa thu"
            tree.insert("", "end", iid=str(r["id"]), values=(r["month"], r["building"], f'{r["code"]} - {r["rname"]}', money(r["total"]), status))
        tree.bind("<Double-1>", lambda e: self.open_bill_detail(int(tree.selection()[0])) if tree.selection() else None)
    def show_buildings(self):
        self.select_nav("buildings")
        self.clear_content()
        h = self.header("Khu / Dãy trọ", "Tạo nhiều khu trọ và quản lý phòng theo từng dãy")
        ctk.CTkButton(h, text="+ Thêm dãy", width=120, command=self.building_dialog).pack(side="right")
        card = self.card(self.content)
        card.grid(row=1, column=0, sticky="nsew", padx=28, pady=(8, 24))
        bar = ctk.CTkFrame(card, fg_color="transparent")
        bar.pack(fill="x", padx=14, pady=14)
        ctk.CTkLabel(bar, text="Danh sách khu / dãy", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left")
        tree = self.tree(card, [("name", "Tên khu / dãy"), ("address", "Địa chỉ / vị trí"), ("rooms", "Số phòng"), ("occupied", "Đang ở"), ("vacant", "Trống"), ("note", "Ghi chú")], [180, 260, 90, 90, 90, 250])
        for r in self.db.query(
            """SELECT b.*,COUNT(r.id) rooms,
               SUM(CASE WHEN r.status='Đang thuê' THEN 1 ELSE 0 END) occupied,
               SUM(CASE WHEN r.status='Trống' THEN 1 ELSE 0 END) vacant
               FROM buildings b LEFT JOIN rooms r ON r.building_id=b.id GROUP BY b.id ORDER BY b.name COLLATE NOCASE"""
        ):
            tree.insert("", "end", iid=str(r["id"]), values=(r["name"], r["address"], r["rooms"] or 0, r["occupied"] or 0, r["vacant"] or 0, r["note"]))
        ctk.CTkButton(bar, text="Xóa", width=80, fg_color="#D94D4D", hover_color="#BC3A3A", command=lambda: self.delete_selected_building(tree)).pack(side="right", padx=5)
        ctk.CTkButton(bar, text="Sửa", width=80, fg_color="#51647D", command=lambda: self.edit_selected_building(tree)).pack(side="right", padx=5)
        tree.bind("<Double-1>", lambda e: self.edit_selected_building(tree))

    def building_dialog(self, building_id=None):
        row = self.db.one("SELECT * FROM buildings WHERE id=?", (building_id,)) if building_id else None
        win = ctk.CTkToplevel(self)
        win.title("Sửa dãy trọ" if row else "Thêm dãy trọ")
        win.geometry("520x430")
        win.transient(self); win.grab_set()
        ctk.CTkLabel(win, text="Thông tin khu / dãy", font=ctk.CTkFont(size=22, weight="bold")).pack(anchor="w", padx=24, pady=(22, 14))
        form = ctk.CTkFrame(win, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=24)

        def field(label, value=""):
            ctk.CTkLabel(form, text=label, font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", pady=(8, 4))
            e = ctk.CTkEntry(form, height=38); e.pack(fill="x"); e.insert(0, str(value)); return e
        name = field("Tên khu / dãy *", row["name"] if row else "")
        address = field("Địa chỉ / vị trí", row["address"] if row else "")
        note = field("Ghi chú", row["note"] if row else "")

        def save():
            if not name.get().strip():
                messagebox.showwarning("Thiếu thông tin", "Vui lòng nhập tên khu / dãy.", parent=win); return
            try:
                if row:
                    self.db.execute("UPDATE buildings SET name=?,address=?,note=? WHERE id=?", (name.get().strip(), address.get().strip(), note.get().strip(), building_id))
                else:
                    self.db.execute("INSERT INTO buildings(name,address,note) VALUES(?,?,?)", (name.get().strip(), address.get().strip(), note.get().strip()))
                win.destroy(); self.show_buildings()
            except sqlite3.IntegrityError:
                messagebox.showerror("Lỗi", "Tên khu / dãy đã tồn tại.", parent=win)
        ctk.CTkButton(win, text="Lưu", height=42, command=save).pack(fill="x", padx=24, pady=22)

    def edit_selected_building(self, tree):
        if not tree.selection():
            messagebox.showinfo("Chọn dãy", "Hãy chọn khu / dãy cần sửa."); return
        self.building_dialog(int(tree.selection()[0]))

    def delete_selected_building(self, tree):
        if not tree.selection():
            messagebox.showinfo("Chọn dãy", "Hãy chọn khu / dãy cần xóa."); return
        bid = int(tree.selection()[0])
        n = self.db.one("SELECT COUNT(*) n FROM rooms WHERE building_id=?", (bid,))["n"]
        if n:
            messagebox.showwarning("Không thể xóa", f"Dãy này đang có {n} phòng. Hãy chuyển/xóa các phòng trước."); return
        if messagebox.askyesno("Xóa dãy", "Bạn chắc chắn muốn xóa khu / dãy này?"):
            self.db.execute("DELETE FROM buildings WHERE id=?", (bid,)); self.show_buildings()

    # ---------------- Rooms ----------------
    def show_rooms(self):
        self.select_nav("rooms")
        self.clear_content()
        h = self.header("Quản lý phòng", "Mỗi phòng thuộc một khu / dãy và có đơn giá điện nước riêng")
        ctk.CTkButton(h, text="+ Thêm phòng", width=120, command=self.room_dialog).pack(side="right")
        card = self.card(self.content)
        card.grid(row=1, column=0, sticky="nsew", padx=28, pady=(8, 24))
        bar = ctk.CTkFrame(card, fg_color="transparent"); bar.pack(fill="x", padx=14, pady=14)
        ctk.CTkLabel(bar, text="Danh sách phòng", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left")
        building_filter = ctk.CTkComboBox(bar, width=180, values=["Tất cả dãy"] + [r["name"] for r in self.db.building_options()])
        building_filter.set("Tất cả dãy"); building_filter.pack(side="left", padx=12)
        cols = [("building", "Dãy"), ("code", "Số phòng"), ("name", "Tên phòng"), ("status", "Trạng thái"), ("rent", "Tiền nhà"), ("elec", "Điện/kWh"), ("water", "Nước/m³"), ("costs", "Phí định kỳ")]
        tree = self.tree(card, cols, [150, 90, 150, 110, 120, 105, 105, 120])

        def reload(*_):
            for i in tree.get_children(): tree.delete(i)
            sql = """SELECT r.*,b.name building_name,COALESCE(SUM(CASE WHEN rc.active=1 THEN rc.amount ELSE 0 END),0) recurring
                     FROM rooms r JOIN buildings b ON b.id=r.building_id LEFT JOIN room_costs rc ON rc.room_id=r.id"""
            params = []
            if building_filter.get() != "Tất cả dãy":
                sql += " WHERE b.name=?"; params.append(building_filter.get())
            sql += " GROUP BY r.id ORDER BY b.name COLLATE NOCASE,r.room_code COLLATE NOCASE"
            for r in self.db.query(sql, tuple(params)):
                tree.insert("", "end", iid=str(r["id"]), values=(r["building_name"], r["room_code"], r["room_name"], r["status"], money(r["rent"]), money(r["electricity_rate"]), money(r["water_rate"]), money(r["recurring"])))
        building_filter.configure(command=reload)
        ctk.CTkButton(bar, text="Chi phí", width=85, fg_color="#198754", hover_color="#157347", command=self.show_costs).pack(side="right", padx=5)
        ctk.CTkButton(bar, text="Xóa", width=75, fg_color="#D94D4D", hover_color="#BC3A3A", command=lambda: self.delete_selected_room(tree)).pack(side="right", padx=5)
        ctk.CTkButton(bar, text="Sửa", width=75, fg_color="#51647D", command=lambda: self.edit_selected_room(tree)).pack(side="right", padx=5)
        tree.bind("<Double-1>", lambda e: self.edit_selected_room(tree)); reload()

    def room_dialog(self, room_id=None):
        row = self.db.get_room(room_id) if room_id else None
        buildings = self.db.building_options()
        if not buildings:
            messagebox.showwarning("Chưa có dãy", "Hãy tạo khu / dãy trước."); return
        win = ctk.CTkToplevel(self); win.title("Sửa phòng" if row else "Thêm phòng"); win.geometry("570x650"); win.transient(self); win.grab_set()
        ctk.CTkLabel(win, text="Thông tin phòng", font=ctk.CTkFont(size=22, weight="bold")).pack(anchor="w", padx=24, pady=(22, 12))
        form = ctk.CTkScrollableFrame(win, fg_color="transparent"); form.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        building_map = {r["name"]: r["id"] for r in buildings}
        ctk.CTkLabel(form, text="Khu / dãy *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=6, pady=(8, 4))
        building = ctk.CTkComboBox(form, values=list(building_map.keys()), height=38); building.pack(fill="x", padx=6)
        if row:
            building.set(row["building_name"])
        else:
            building.set(list(building_map.keys())[0])

        def field(label, value=""):
            ctk.CTkLabel(form, text=label, font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=6, pady=(8, 4))
            e = ctk.CTkEntry(form, height=38); e.pack(fill="x", padx=6); e.insert(0, str(value)); return e
        code = field("Số phòng *", row["room_code"] if row else "")
        name = field("Tên phòng", row["room_name"] if row else "")
        rent = field("Tiền nhà / tháng", row["rent"] if row else "0")
        elec = field("Đơn giá điện / kWh", row["electricity_rate"] if row else self.db.get_setting("default_electricity_rate", "3500"))
        water = field("Đơn giá nước / m³", row["water_rate"] if row else self.db.get_setting("default_water_rate", "15000"))
        ctk.CTkLabel(form, text="Trạng thái", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=6, pady=(8, 4))
        status = ctk.CTkComboBox(form, values=["Trống", "Đang thuê", "Bảo trì"], height=38); status.pack(fill="x", padx=6); status.set(row["status"] if row else "Trống")
        note = field("Ghi chú", row["note"] if row else "")
        ctk.CTkLabel(form, text="Các phí như dịch vụ/rác/Internet được quản lý ở mục Chi phí.", text_color="#748397", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=6, pady=(12, 4))

        def save():
            if not code.get().strip():
                messagebox.showwarning("Thiếu thông tin", "Vui lòng nhập số phòng.", parent=win); return
            bid = building_map.get(building.get())
            vals = (bid, code.get().strip(), name.get().strip(), num(rent.get()), num(elec.get()), num(water.get()), status.get(), note.get().strip())
            try:
                if row:
                    self.db.execute("UPDATE rooms SET building_id=?,room_code=?,room_name=?,rent=?,electricity_rate=?,water_rate=?,status=?,note=? WHERE id=?", vals + (room_id,))
                else:
                    cur = self.db.execute("INSERT INTO rooms(building_id,room_code,room_name,rent,electricity_rate,water_rate,status,note) VALUES(?,?,?,?,?,?,?,?)", vals)
                    rid = cur.lastrowid
                    defaults = [("Dịch vụ", num(self.db.get_setting("default_service_fee", "0"))), ("Rác", num(self.db.get_setting("default_trash_fee", "0")))]
                    for cname, amount in defaults:
                        if amount > 0:
                            self.db.execute("INSERT INTO room_costs(room_id,name,amount,active,note) VALUES(?,?,?,?,?)", (rid, cname, amount, 1, "Phí mặc định khi tạo phòng"))
                win.destroy(); self.show_rooms()
            except sqlite3.IntegrityError:
                messagebox.showerror("Lỗi", "Số phòng đã tồn tại trong khu / dãy này.", parent=win)
        ctk.CTkButton(win, text="Lưu thông tin", height=42, command=save).pack(fill="x", padx=24, pady=(0, 20))

    def edit_selected_room(self, tree):
        if not tree.selection():
            messagebox.showinfo("Chọn phòng", "Hãy chọn một phòng cần sửa."); return
        self.room_dialog(int(tree.selection()[0]))

    def delete_selected_room(self, tree):
        if not tree.selection():
            messagebox.showinfo("Chọn phòng", "Hãy chọn một phòng cần xóa."); return
        rid = int(tree.selection()[0])
        if messagebox.askyesno("Xóa phòng", "Xóa phòng sẽ xóa người thuê, chỉ số, chi phí và hóa đơn liên quan. Tiếp tục?"):
            self.db.execute("DELETE FROM rooms WHERE id=?", (rid,)); self.show_rooms()

    # ---------------- Tenants ----------------
    def show_tenants(self):
        self.select_nav("tenants"); self.clear_content()
        h = self.header("Người thuê & cư trú", "Theo dõi người ở, CCCD, tạm trú và tạm vắng")
        ctk.CTkButton(h, text="+ Thêm người", width=125, command=self.tenant_dialog).pack(side="right")
        card = self.card(self.content); card.grid(row=1, column=0, sticky="nsew", padx=28, pady=(8, 24))
        bar = ctk.CTkFrame(card, fg_color="transparent"); bar.pack(fill="x", padx=14, pady=14)
        ctk.CTkLabel(bar, text="Danh sách người thuê", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left")
        cols = [("building", "Dãy"), ("room", "Phòng"), ("name", "Họ tên"), ("phone", "Điện thoại"), ("cccd", "CCCD"), ("res", "Tạm trú"), ("abs", "Tạm vắng"), ("active", "Đang ở"), ("date", "Ngày vào")]
        tree = self.tree(card, cols, [130, 90, 160, 115, 140, 95, 90, 90, 105])
        rows = self.db.query("""SELECT t.*,r.room_code,b.name building_name FROM tenants t JOIN rooms r ON r.id=t.room_id JOIN buildings b ON b.id=r.building_id ORDER BY t.active DESC,b.name,r.room_code,t.full_name""")
        for r in rows:
            tree.insert("", "end", iid=str(r["id"]), values=(r["building_name"], r["room_code"], r["full_name"], r["phone"], r["cccd"], "Đã đăng ký" if r["temporary_residence"] else "Chưa", "Có" if r["temporary_absence"] else "Không", "Có" if r["active"] else "Đã rời", r["move_in_date"]))
        ctk.CTkButton(bar, text="Xóa", width=80, fg_color="#D94D4D", hover_color="#BC3A3A", command=lambda: self.delete_selected_tenant(tree)).pack(side="right", padx=5)
        ctk.CTkButton(bar, text="Sửa", width=80, fg_color="#51647D", command=lambda: self.edit_selected_tenant(tree)).pack(side="right", padx=5)
        tree.bind("<Double-1>", lambda e: self.edit_selected_tenant(tree))

    def tenant_dialog(self, tenant_id=None):
        row = self.db.one("SELECT * FROM tenants WHERE id=?", (tenant_id,)) if tenant_id else None
        room_map = self.room_label_map()
        if not room_map:
            messagebox.showwarning("Chưa có phòng", "Vui lòng tạo phòng trước khi thêm người thuê."); return
        win = ctk.CTkToplevel(self); win.title("Sửa người thuê" if row else "Thêm người thuê"); win.geometry("590x720"); win.transient(self); win.grab_set()
        ctk.CTkLabel(win, text="Thông tin người thuê", font=ctk.CTkFont(size=22, weight="bold")).pack(anchor="w", padx=24, pady=(22, 12))
        form = ctk.CTkScrollableFrame(win, fg_color="transparent"); form.pack(fill="both", expand=True, padx=18)
        labels = list(room_map.keys())
        ctk.CTkLabel(form, text="Phòng *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=6, pady=(8, 4))
        room_combo = ctk.CTkComboBox(form, values=labels, height=38); room_combo.pack(fill="x", padx=6)
        room_combo.set(labels[0])
        if row:
            for label, rid in room_map.items():
                if rid == row["room_id"]: room_combo.set(label); break

        def field(label, value=""):
            ctk.CTkLabel(form, text=label, font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=6, pady=(8, 4))
            e = ctk.CTkEntry(form, height=38); e.pack(fill="x", padx=6); e.insert(0, str(value)); return e
        name = field("Họ và tên *", row["full_name"] if row else "")
        phone = field("Điện thoại", row["phone"] if row else "")
        cccd = field("CCCD", row["cccd"] if row else "")
        move_in = field("Ngày vào (YYYY-MM-DD)", row["move_in_date"] if row else datetime.now().strftime("%Y-%m-%d"))
        move_out = field("Ngày rời (nếu có)", row["move_out_date"] if row else "")
        note = field("Ghi chú", row["note"] if row else "")
        temp_res = ctk.BooleanVar(value=bool(row["temporary_residence"]) if row else False)
        temp_abs = ctk.BooleanVar(value=bool(row["temporary_absence"]) if row else False)
        active = ctk.BooleanVar(value=bool(row["active"]) if row else True)
        ctk.CTkCheckBox(form, text="Đã đăng ký tạm trú", variable=temp_res).pack(anchor="w", padx=6, pady=(16, 5))
        ctk.CTkCheckBox(form, text="Đang khai báo tạm vắng", variable=temp_abs).pack(anchor="w", padx=6, pady=5)
        ctk.CTkCheckBox(form, text="Hiện đang ở", variable=active).pack(anchor="w", padx=6, pady=5)

        def save():
            if not name.get().strip():
                messagebox.showwarning("Thiếu thông tin", "Vui lòng nhập họ tên.", parent=win); return
            rid = room_map.get(room_combo.get())
            vals = (rid, name.get().strip(), phone.get().strip(), cccd.get().strip(), move_in.get().strip(), move_out.get().strip(), int(temp_res.get()), int(temp_abs.get()), int(active.get()), note.get().strip())
            if row:
                self.db.execute("UPDATE tenants SET room_id=?,full_name=?,phone=?,cccd=?,move_in_date=?,move_out_date=?,temporary_residence=?,temporary_absence=?,active=?,note=? WHERE id=?", vals + (tenant_id,))
            else:
                self.db.execute("INSERT INTO tenants(room_id,full_name,phone,cccd,move_in_date,move_out_date,temporary_residence,temporary_absence,active,note) VALUES(?,?,?,?,?,?,?,?,?,?)", vals)
            self.refresh_room_status(rid)
            if row and row["room_id"] != rid: self.refresh_room_status(row["room_id"])
            win.destroy(); self.show_tenants()
        ctk.CTkButton(win, text="Lưu người thuê", height=42, command=save).pack(fill="x", padx=24, pady=22)

    def refresh_room_status(self, room_id):
        n = self.db.one("SELECT COUNT(*) n FROM tenants WHERE room_id=? AND active=1", (room_id,))["n"]
        room = self.db.get_room(room_id)
        if room and room["status"] != "Bảo trì":
            self.db.execute("UPDATE rooms SET status=? WHERE id=?", ("Đang thuê" if n else "Trống", room_id))

    def edit_selected_tenant(self, tree):
        if not tree.selection(): messagebox.showinfo("Chọn người thuê", "Hãy chọn một người cần sửa."); return
        self.tenant_dialog(int(tree.selection()[0]))

    def delete_selected_tenant(self, tree):
        if not tree.selection(): messagebox.showinfo("Chọn người thuê", "Hãy chọn một người cần xóa."); return
        tid = int(tree.selection()[0]); row = self.db.one("SELECT room_id FROM tenants WHERE id=?", (tid,))
        if messagebox.askyesno("Xóa", "Bạn chắc chắn muốn xóa người thuê này?"):
            self.db.execute("DELETE FROM tenants WHERE id=?", (tid,))
            if row: self.refresh_room_status(row["room_id"])
            self.show_tenants()

    # ---------------- Billing ----------------
    def show_billing(self):
        self.select_nav("billing"); self.clear_content()
        self.header("Tính tiền tháng", "3 bước: Chọn phòng → Nhập chỉ số mới → Bấm Tạo hóa đơn")
        body = ctk.CTkFrame(self.content, fg_color="transparent"); body.grid(row=1, column=0, sticky="nsew", padx=28, pady=(8, 24)); body.grid_columnconfigure(0, weight=1); body.grid_columnconfigure(1, weight=1); body.grid_rowconfigure(0, weight=1)
        left = self.card(body); left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        right = self.card(body); right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        ctk.CTkLabel(left, text="BƯỚC 1 & 2 — Chọn phòng và nhập chỉ số", font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", padx=18, pady=(18, 4))
        ctk.CTkLabel(left, text="Bạn chỉ cần nhập chỉ số MỚI. Chỉ số cũ được lấy tự động từ tháng trước.", font=ctk.CTkFont(size=10), text_color="#6F7D90").pack(anchor="w", padx=18, pady=(0, 8))
        room_map = self.room_label_map(); labels = list(room_map.keys()) or ["Chưa có phòng"]

        def labelled(parent, label, default=""):
            ctk.CTkLabel(parent, text=label, font=ctk.CTkFont(size=12, weight="bold"), text_color="#45566D").pack(anchor="w", padx=18, pady=(9, 4))
            e = ctk.CTkEntry(parent, height=38); e.pack(fill="x", padx=18); e.insert(0, default); return e
        ctk.CTkLabel(left, text="Phòng", font=ctk.CTkFont(size=12, weight="bold"), text_color="#45566D").pack(anchor="w", padx=18, pady=(5, 4))
        room_combo = ctk.CTkComboBox(left, values=labels, height=38); room_combo.pack(fill="x", padx=18); room_combo.set(labels[0])
        month_e = labelled(left, "Tháng (YYYY-MM)", current_month())
        e_old = labelled(left, "Điện cũ", "0"); e_new = labelled(left, "Điện mới", "0")
        w_old = labelled(left, "Nước cũ", "0"); w_new = labelled(left, "Nước mới", "0")
        preview = ctk.CTkTextbox(right, corner_radius=10, font=("Consolas", 12), fg_color="#F8FAFD"); preview.pack(fill="both", expand=True, padx=18, pady=(18, 12)); preview.configure(state="disabled")

        def room_id(): return room_map.get(room_combo.get())
        def load_values(*_):
            rid = room_id(); month = month_e.get().strip()
            if not rid or not month: return
            saved = self.db.one("SELECT * FROM meter_readings WHERE room_id=? AND month=?", (rid, month)); prev = self.db.get_previous_reading(rid, month)
            vals = {e_old: saved["electricity_old"] if saved else (prev["electricity_new"] if prev else 0), e_new: saved["electricity_new"] if saved else (prev["electricity_new"] if prev else 0), w_old: saved["water_old"] if saved else (prev["water_new"] if prev else 0), w_new: saved["water_new"] if saved else (prev["water_new"] if prev else 0)}
            for ent, v in vals.items(): ent.delete(0, "end"); ent.insert(0, str(v))
            update_preview()

        def calc():
            rid = room_id()
            if not rid: return None
            room = self.db.get_room(rid); eu = max(num(e_new.get()) - num(e_old.get()), 0); wu = max(num(w_new.get()) - num(w_old.get()), 0); month = month_e.get().strip()
            recurring = self.db.recurring_costs(rid, True); extras = self.db.extras_for_month(rid, month)
            ea = eu * room["electricity_rate"]; wa = wu * room["water_rate"]
            recurring_total = sum(x["amount"] for x in recurring); extra_total = sum(x["amount"] for x in extras)
            total = room["rent"] + ea + wa + recurring_total + extra_total
            return room, eu, wu, recurring, extras, ea, wa, recurring_total, extra_total, total

        def update_preview(*_):
            c = calc(); preview.configure(state="normal"); preview.delete("1.0", "end")
            if not c:
                preview.insert("end", "Chưa có phòng để tính hóa đơn.")
            else:
                room, eu, wu, recurring, extras, ea, wa, recurring_total, extra_total, total = c
                lines = [f"HÓA ĐƠN DỰ KIẾN - {month_e.get().strip()}", f"Dãy: {room['building_name']}", f"Phòng: {room['room_code']} - {room['room_name']}", "─" * 48, f"Tiền nhà            {money(room['rent']):>20}", f"Điện {eu:g} kWh          {money(ea):>20}", f"Nước {wu:g} m³           {money(wa):>20}"]
                for item in recurring: lines.append(f"{item['name'][:20]:<20} {money(item['amount']):>20}")
                for item in extras: lines.append(f"PS: {item['description'][:16]:<16} {money(item['amount']):>20}")
                lines += ["═" * 48, f"TỔNG                {money(total):>20}"]
                preview.insert("end", "\n".join(lines))
            preview.configure(state="disabled")

        def save_reading():
            rid = room_id(); month = month_e.get().strip()
            if not rid or not month: messagebox.showwarning("Thiếu dữ liệu", "Vui lòng chọn phòng và tháng."); return False
            if num(e_new.get()) < num(e_old.get()) or num(w_new.get()) < num(w_old.get()): messagebox.showwarning("Chỉ số không hợp lệ", "Chỉ số mới phải lớn hơn hoặc bằng chỉ số cũ."); return False
            self.db.execute("""INSERT INTO meter_readings(room_id,month,electricity_old,electricity_new,water_old,water_new) VALUES(?,?,?,?,?,?)
                ON CONFLICT(room_id,month) DO UPDATE SET electricity_old=excluded.electricity_old,electricity_new=excluded.electricity_new,water_old=excluded.water_old,water_new=excluded.water_new""", (rid, month, num(e_old.get()), num(e_new.get()), num(w_old.get()), num(w_new.get())))
            update_preview(); return True

        def create_bill():
            if not save_reading(): return
            rid = room_id(); month = month_e.get().strip(); c = calc()
            room, eu, wu, recurring, extras, ea, wa, recurring_total, extra_total, total = c
            existing = self.db.one("SELECT * FROM bills WHERE room_id=? AND month=?", (rid, month))
            if existing and existing["status"] == "Đã thanh toán": messagebox.showwarning("Đã thanh toán", "Hóa đơn này đã thanh toán. Hãy chuyển về chưa thanh toán nếu muốn cập nhật."); return
            tenants = self.db.query("SELECT full_name FROM tenants WHERE room_id=? AND active=1 ORDER BY full_name", (rid,))
            tenant_names = ", ".join(x["full_name"] for x in tenants)
            items = [{"name": x["name"], "amount": x["amount"], "kind": "Phí định kỳ"} for x in recurring] + [{"name": x["description"], "amount": x["amount"], "kind": "Phát sinh tháng"} for x in extras]
            service_fee = sum(x["amount"] for x in recurring if x["name"].strip().lower() == "dịch vụ")
            trash_fee = sum(x["amount"] for x in recurring if x["name"].strip().lower() == "rác")
            vals = (rid, month, room["rent"], eu, room["electricity_rate"], ea, wu, room["water_rate"], wa, service_fee, trash_fee, recurring_total, extra_total, json.dumps(items, ensure_ascii=False), room["building_name"], room["room_code"], room["room_name"], tenant_names, total)
            self.db.execute("""INSERT INTO bills(room_id,month,rent,electricity_units,electricity_rate,electricity_amount,water_units,water_rate,water_amount,service_fee,trash_fee,recurring_costs_amount,extras_amount,cost_items_json,building_name,room_code,room_name,tenant_names,total)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(room_id,month) DO UPDATE SET rent=excluded.rent,electricity_units=excluded.electricity_units,electricity_rate=excluded.electricity_rate,electricity_amount=excluded.electricity_amount,water_units=excluded.water_units,water_rate=excluded.water_rate,water_amount=excluded.water_amount,service_fee=excluded.service_fee,trash_fee=excluded.trash_fee,recurring_costs_amount=excluded.recurring_costs_amount,extras_amount=excluded.extras_amount,cost_items_json=excluded.cost_items_json,building_name=excluded.building_name,room_code=excluded.room_code,room_name=excluded.room_name,tenant_names=excluded.tenant_names,total=excluded.total""", vals)
            bill_row = self.db.one("SELECT id FROM bills WHERE room_id=? AND month=?", (rid, month))
            update_preview()
            if messagebox.askyesno("Đã tạo hóa đơn", f"Đã tạo hóa đơn {month} cho {room['building_name']} / phòng {room['room_code']}.\n\nTổng tiền: {money(total)}\n\nBạn có muốn xuất PDF ngay không?"):
                if bill_row:
                    self.export_bill_pdf(int(bill_row["id"]))

        buttons = ctk.CTkFrame(left, fg_color="transparent"); buttons.pack(fill="x", padx=18, pady=18)
        ctk.CTkButton(buttons, text="Lưu tạm chỉ số", height=40, fg_color="#51647D", command=save_reading).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ctk.CTkButton(buttons, text="BƯỚC 3 — TẠO HÓA ĐƠN", height=40, command=create_bill).pack(side="left", fill="x", expand=True, padx=(5, 0))
        ctk.CTkButton(right, text="Thêm / sửa khoản phí", height=40, fg_color="#198754", hover_color="#157347", command=self.show_costs).pack(fill="x", padx=18, pady=(0, 8))
        ctk.CTkButton(right, text="Xem / in hóa đơn", height=40, command=self.show_history).pack(fill="x", padx=18, pady=(0, 18))
        room_combo.configure(command=lambda _: load_values()); month_e.bind("<FocusOut>", load_values)
        for ent in [e_old, e_new, w_old, w_new]: ent.bind("<KeyRelease>", update_preview)
        if room_map: load_values()
        else: update_preview()

    # ---------------- Costs ----------------
    def show_costs(self):
        self.select_nav("costs"); self.clear_content()
        self.header("Chi phí", "Thêm, sửa, xóa phí định kỳ và khoản phát sinh theo từng tháng")
        tabs = ctk.CTkTabview(self.content, fg_color="white", segmented_button_selected_color="#1677FF")
        tabs.grid(row=1, column=0, sticky="nsew", padx=28, pady=(8, 24)); tabs.add("Phí định kỳ"); tabs.add("Phát sinh theo tháng")
        self.build_recurring_cost_tab(tabs.tab("Phí định kỳ")); self.build_extra_cost_tab(tabs.tab("Phát sinh theo tháng"))

    def build_recurring_cost_tab(self, parent):
        parent.grid_columnconfigure(1, weight=1); parent.grid_rowconfigure(0, weight=1)
        form = ctk.CTkFrame(parent, fg_color="#F8FAFD", corner_radius=12, width=330); form.grid(row=0, column=0, sticky="nsw", padx=(10, 7), pady=12); form.grid_propagate(False)
        table_card = ctk.CTkFrame(parent, fg_color="white"); table_card.grid(row=0, column=1, sticky="nsew", padx=(7, 10), pady=12)
        ctk.CTkLabel(form, text="Phí định kỳ", font=ctk.CTkFont(size=17, weight="bold")).pack(anchor="w", padx=18, pady=(18, 10))
        room_map = self.room_label_map(); labels = list(room_map.keys()) or ["Chưa có phòng"]
        ctk.CTkLabel(form, text="Phòng", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=18, pady=(8, 4))
        room_c = ctk.CTkComboBox(form, values=labels); room_c.pack(fill="x", padx=18); room_c.set(labels[0])

        def ent(label, default=""):
            ctk.CTkLabel(form, text=label, font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=18, pady=(10, 4)); e = ctk.CTkEntry(form); e.pack(fill="x", padx=18); e.insert(0, default); return e
        name = ent("Tên chi phí", ""); amount = ent("Số tiền / tháng", "0"); note = ent("Ghi chú", "")
        active = ctk.BooleanVar(value=True); ctk.CTkCheckBox(form, text="Đang áp dụng", variable=active).pack(anchor="w", padx=18, pady=(14, 6))
        selected_id = {"value": None}
        tree = self.tree(table_card, [("building", "Dãy"), ("room", "Phòng"), ("name", "Tên chi phí"), ("amount", "Số tiền"), ("active", "Áp dụng"), ("note", "Ghi chú")], [140, 100, 170, 120, 90, 240])

        def reload():
            for i in tree.get_children(): tree.delete(i)
            for r in self.db.query("""SELECT rc.*,r.room_code,b.name building_name FROM room_costs rc JOIN rooms r ON r.id=rc.room_id JOIN buildings b ON b.id=r.building_id ORDER BY b.name,r.room_code,rc.name"""):
                tree.insert("", "end", iid=str(r["id"]), values=(r["building_name"], r["room_code"], r["name"], money(r["amount"]), "Có" if r["active"] else "Không", r["note"]))

        def clear_form():
            selected_id["value"] = None
            for e in [name, amount, note]: e.delete(0, "end")
            amount.insert(0, "0"); active.set(True)

        def load_selected(*_):
            if not tree.selection(): return
            cid = int(tree.selection()[0]); r = self.db.one("SELECT * FROM room_costs WHERE id=?", (cid,))
            if not r: return
            selected_id["value"] = cid
            for label, rid in room_map.items():
                if rid == r["room_id"]: room_c.set(label); break
            name.delete(0, "end"); name.insert(0, r["name"]); amount.delete(0, "end"); amount.insert(0, str(r["amount"])); note.delete(0, "end"); note.insert(0, r["note"]); active.set(bool(r["active"]))

        def save_new():
            rid = room_map.get(room_c.get())
            if not rid or not name.get().strip(): messagebox.showwarning("Thiếu thông tin", "Chọn phòng và nhập tên chi phí."); return
            self.db.execute("INSERT INTO room_costs(room_id,name,amount,active,note) VALUES(?,?,?,?,?)", (rid, name.get().strip(), num(amount.get()), int(active.get()), note.get().strip())); clear_form(); reload()

        def save_edit():
            cid = selected_id["value"]
            if not cid: messagebox.showinfo("Chọn chi phí", "Chọn một khoản trong bảng để sửa."); return
            rid = room_map.get(room_c.get())
            self.db.execute("UPDATE room_costs SET room_id=?,name=?,amount=?,active=?,note=? WHERE id=?", (rid, name.get().strip(), num(amount.get()), int(active.get()), note.get().strip(), cid)); clear_form(); reload()

        def delete():
            cid = selected_id["value"] or (int(tree.selection()[0]) if tree.selection() else None)
            if not cid: messagebox.showinfo("Chọn chi phí", "Chọn khoản cần xóa."); return
            if messagebox.askyesno("Xóa chi phí", "Xóa khoản phí định kỳ đã chọn?"):
                self.db.execute("DELETE FROM room_costs WHERE id=?", (cid,)); clear_form(); reload()
        ctk.CTkButton(form, text="+ Thêm mới", command=save_new).pack(fill="x", padx=18, pady=(14, 5))
        ctk.CTkButton(form, text="Lưu sửa", fg_color="#51647D", command=save_edit).pack(fill="x", padx=18, pady=5)
        ctk.CTkButton(form, text="Xóa", fg_color="#D94D4D", hover_color="#BC3A3A", command=delete).pack(fill="x", padx=18, pady=5)
        ctk.CTkButton(form, text="Bỏ chọn", fg_color="transparent", border_width=1, text_color="#33445C", command=clear_form).pack(fill="x", padx=18, pady=5)
        tree.bind("<<TreeviewSelect>>", load_selected); reload()

    def build_extra_cost_tab(self, parent):
        parent.grid_columnconfigure(1, weight=1); parent.grid_rowconfigure(0, weight=1)
        form = ctk.CTkFrame(parent, fg_color="#F8FAFD", corner_radius=12, width=330); form.grid(row=0, column=0, sticky="nsw", padx=(10, 7), pady=12); form.grid_propagate(False)
        table_card = ctk.CTkFrame(parent, fg_color="white"); table_card.grid(row=0, column=1, sticky="nsew", padx=(7, 10), pady=12)
        ctk.CTkLabel(form, text="Phát sinh theo tháng", font=ctk.CTkFont(size=17, weight="bold")).pack(anchor="w", padx=18, pady=(18, 10))
        room_map = self.room_label_map(); labels = list(room_map.keys()) or ["Chưa có phòng"]
        ctk.CTkLabel(form, text="Phòng", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=18, pady=(8, 4))
        room_c = ctk.CTkComboBox(form, values=labels); room_c.pack(fill="x", padx=18); room_c.set(labels[0])

        def ent(label, default=""):
            ctk.CTkLabel(form, text=label, font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=18, pady=(10, 4)); e = ctk.CTkEntry(form); e.pack(fill="x", padx=18); e.insert(0, default); return e
        month = ent("Tháng (YYYY-MM)", current_month()); desc = ent("Nội dung", ""); amount = ent("Số tiền", "0")
        selected_id = {"value": None}
        tree = self.tree(table_card, [("month", "Tháng"), ("building", "Dãy"), ("room", "Phòng"), ("desc", "Nội dung"), ("amount", "Số tiền")], [90, 140, 95, 280, 120])

        def reload():
            for i in tree.get_children(): tree.delete(i)
            for r in self.db.query("""SELECT e.*,r.room_code,b.name building_name FROM extras e JOIN rooms r ON r.id=e.room_id JOIN buildings b ON b.id=r.building_id ORDER BY e.month DESC,b.name,r.room_code,e.id DESC"""):
                tree.insert("", "end", iid=str(r["id"]), values=(r["month"], r["building_name"], r["room_code"], r["description"], money(r["amount"])))

        def clear_form():
            selected_id["value"] = None; month.delete(0, "end"); month.insert(0, current_month()); desc.delete(0, "end"); amount.delete(0, "end"); amount.insert(0, "0")

        def load_selected(*_):
            if not tree.selection(): return
            eid = int(tree.selection()[0]); r = self.db.one("SELECT * FROM extras WHERE id=?", (eid,))
            if not r: return
            selected_id["value"] = eid
            for label, rid in room_map.items():
                if rid == r["room_id"]: room_c.set(label); break
            month.delete(0, "end"); month.insert(0, r["month"]); desc.delete(0, "end"); desc.insert(0, r["description"]); amount.delete(0, "end"); amount.insert(0, str(r["amount"]))

        def add():
            rid = room_map.get(room_c.get())
            if not rid or not desc.get().strip(): messagebox.showwarning("Thiếu thông tin", "Chọn phòng và nhập nội dung phát sinh."); return
            self.db.execute("INSERT INTO extras(room_id,month,description,amount) VALUES(?,?,?,?)", (rid, month.get().strip(), desc.get().strip(), num(amount.get()))); clear_form(); reload()

        def save_edit():
            eid = selected_id["value"]
            if not eid: messagebox.showinfo("Chọn khoản", "Chọn một khoản phát sinh trong bảng để sửa."); return
            rid = room_map.get(room_c.get())
            self.db.execute("UPDATE extras SET room_id=?,month=?,description=?,amount=? WHERE id=?", (rid, month.get().strip(), desc.get().strip(), num(amount.get()), eid)); clear_form(); reload()

        def delete():
            eid = selected_id["value"] or (int(tree.selection()[0]) if tree.selection() else None)
            if not eid: messagebox.showinfo("Chọn khoản", "Chọn khoản cần xóa."); return
            if messagebox.askyesno("Xóa", "Xóa khoản phát sinh đã chọn?"):
                self.db.execute("DELETE FROM extras WHERE id=?", (eid,)); clear_form(); reload()
        ctk.CTkButton(form, text="+ Thêm mới", command=add).pack(fill="x", padx=18, pady=(14, 5))
        ctk.CTkButton(form, text="Lưu sửa", fg_color="#51647D", command=save_edit).pack(fill="x", padx=18, pady=5)
        ctk.CTkButton(form, text="Xóa", fg_color="#D94D4D", hover_color="#BC3A3A", command=delete).pack(fill="x", padx=18, pady=5)
        ctk.CTkButton(form, text="Bỏ chọn", fg_color="transparent", border_width=1, text_color="#33445C", command=clear_form).pack(fill="x", padx=18, pady=5)
        tree.bind("<<TreeviewSelect>>", load_selected); reload()

    # ---------------- History / PDF ----------------
    def show_history(self):
        self.select_nav("history"); self.clear_content()
        self.header("Hóa đơn / Thu tiền", "Chọn hóa đơn rồi bấm Đã thu, Chi tiết hoặc PDF")
        card = self.card(self.content); card.grid(row=1, column=0, sticky="nsew", padx=28, pady=(8, 24))
        bar = ctk.CTkFrame(card, fg_color="transparent"); bar.pack(fill="x", padx=14, pady=14)
        ctk.CTkLabel(bar, text="Tháng:", font=ctk.CTkFont(size=12, weight="bold")).pack(side="left")
        month = ctk.CTkEntry(bar, width=105); month.pack(side="left", padx=6); month.insert(0, current_month())
        building = ctk.CTkComboBox(bar, width=160, values=["Tất cả dãy"] + [r["name"] for r in self.db.building_options()]); building.set("Tất cả dãy"); building.pack(side="left", padx=5)
        status = ctk.CTkComboBox(bar, width=145, values=["Tất cả", "Chưa thanh toán", "Đã thanh toán"]); status.set("Tất cả"); status.pack(side="left", padx=5)
        cols = [("month", "Tháng"), ("building", "Dãy"), ("room", "Phòng"), ("rent", "Tiền nhà"), ("electric", "Điện"), ("water", "Nước"), ("other", "Chi phí khác"), ("total", "Tổng"), ("status", "Trạng thái")]
        tree = self.tree(card, cols, [85, 125, 110, 105, 105, 105, 120, 120, 125])

        def reload():
            for i in tree.get_children(): tree.delete(i)
            where, params = [], []
            if month.get().strip(): where.append("b.month=?"); params.append(month.get().strip())
            if status.get() != "Tất cả": where.append("b.status=?"); params.append(status.get())
            if building.get() != "Tất cả dãy": where.append("COALESCE(NULLIF(b.building_name,''),bl.name)=?"); params.append(building.get())
            sql = """SELECT b.*,COALESCE(NULLIF(b.building_name,''),bl.name) building,COALESCE(NULLIF(b.room_code,''),r.room_code) code,COALESCE(NULLIF(b.room_name,''),r.room_name) rname FROM bills b JOIN rooms r ON r.id=b.room_id JOIN buildings bl ON bl.id=r.building_id"""
            if where: sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY b.month DESC,building,code"
            for r in self.db.query(sql, tuple(params)):
                other = (r["recurring_costs_amount"] or (r["service_fee"] + r["trash_fee"])) + r["extras_amount"]
                tree.insert("", "end", iid=str(r["id"]), values=(r["month"], r["building"], f'{r["code"]} - {r["rname"]}', money(r["rent"]), money(r["electricity_amount"]), money(r["water_amount"]), money(other), money(r["total"]), r["status"]))

        def mark_paid(paid=True):
            if not tree.selection(): messagebox.showinfo("Chọn hóa đơn", "Hãy chọn một hóa đơn."); return
            bid = int(tree.selection()[0])
            if paid: self.db.execute("UPDATE bills SET status='Đã thanh toán',paid_at=? WHERE id=?", (datetime.now().strftime("%Y-%m-%d %H:%M"), bid))
            else: self.db.execute("UPDATE bills SET status='Chưa thanh toán',paid_at='' WHERE id=?", (bid,))
            reload()
        ctk.CTkButton(bar, text="Lọc", width=60, command=reload).pack(side="left", padx=4)
        ctk.CTkButton(bar, text="Tất cả tháng", width=95, fg_color="#51647D", command=lambda: (month.delete(0, "end"), reload())).pack(side="left", padx=4)
        ctk.CTkButton(bar, text="PDF", width=65, fg_color="#C23C3C", hover_color="#A83232", command=lambda: self.export_selected_pdf(tree)).pack(side="right", padx=4)
        ctk.CTkButton(bar, text="CSV", width=65, fg_color="#198754", hover_color="#157347", command=lambda: self.export_history_csv(tree)).pack(side="right", padx=4)
        ctk.CTkButton(bar, text="Chưa thu", width=78, fg_color="#D28A18", command=lambda: mark_paid(False)).pack(side="right", padx=4)
        ctk.CTkButton(bar, text="Đã thu", width=72, command=lambda: mark_paid(True)).pack(side="right", padx=4)
        ctk.CTkButton(bar, text="Chi tiết", width=75, fg_color="#51647D", command=lambda: self.open_bill_detail(int(tree.selection()[0])) if tree.selection() else messagebox.showinfo("Chọn hóa đơn", "Hãy chọn một hóa đơn.")).pack(side="right", padx=4)
        tree.bind("<Double-1>", lambda e: self.open_bill_detail(int(tree.selection()[0])) if tree.selection() else None); reload()

    def bill_cost_items(self, b):
        try:
            items = json.loads(b["cost_items_json"] or "[]")
            if isinstance(items, list) and items: return items
        except Exception:
            pass
        items = []
        if b["service_fee"]: items.append({"name": "Dịch vụ", "amount": b["service_fee"], "kind": "Phí định kỳ"})
        if b["trash_fee"]: items.append({"name": "Rác", "amount": b["trash_fee"], "kind": "Phí định kỳ"})
        if b["extras_amount"]: items.append({"name": "Phát sinh", "amount": b["extras_amount"], "kind": "Phát sinh tháng"})
        return items

    def bill_payload(self, bill_id):
        b = self.db.bill_details(bill_id)
        if not b: return None
        qr_enabled = self.db.get_setting("payment_qr_enabled", "1") == "1"
        bank_bin = self.db.get_setting("payment_bank_bin", "").strip()
        account_no = self.db.get_setting("payment_account_no", "").strip()
        payment = None
        if qr_enabled and bank_bin and account_no:
            payment = {
                "bank_bin": bank_bin,
                "bank_name": self.db.get_setting("payment_bank_name", "").strip(),
                "account_no": account_no,
                "account_name": self.db.get_setting("payment_account_name", "").strip(),
                "note": clean_transfer_note(
                    self.db.get_setting("payment_note_prefix", "TIEN TRO"),
                    b["display_room_code"],
                    b["month"],
                ),
                "template": "qr_only",
            }
        return {
            "property_name": self.db.get_setting("property_name", "NHÀ TRỌ"),
            "owner_phone": self.db.get_setting("owner_phone", ""),
            "month": b["month"], "building_name": b["display_building_name"],
            "room_code": b["display_room_code"], "room_name": b["display_room_name"],
            "tenant_names": b["tenant_names"], "rent": b["rent"],
            "electricity_units": b["electricity_units"], "electricity_rate": b["electricity_rate"],
            "electricity_amount": b["electricity_amount"], "water_units": b["water_units"],
            "water_rate": b["water_rate"], "water_amount": b["water_amount"],
            "cost_items": self.bill_cost_items(b), "total": b["total"], "status": b["status"],
            "created_at": b["created_at"], "paid_at": b["paid_at"], "payment": payment,
        }
    def open_bill_detail(self, bill_id):
        b = self.db.bill_details(bill_id)
        if not b: return
        win = ctk.CTkToplevel(self)
        win.title(f"Hóa đơn {b['display_room_code']} - {b['month']}")
        win.geometry("620x735")
        win.transient(self); win.grab_set(); win.configure(fg_color=BG)
        top = ctk.CTkFrame(win, fg_color="transparent")
        top.pack(fill="x", padx=24, pady=(22, 10))
        ctk.CTkLabel(top, text=self.db.get_setting("property_name", "NHÀ TRỌ"), font=ctk.CTkFont(size=14, weight="bold"), text_color=MUTED).pack(anchor="w")
        ctk.CTkLabel(top, text=f"Hóa đơn tháng {b['month']}", font=ctk.CTkFont(size=25, weight="bold"), text_color=TEXT).pack(anchor="w", pady=(2, 0))
        ctk.CTkLabel(top, text=f"{b['display_building_name']}  •  Phòng {b['display_room_code']}", font=ctk.CTkFont(size=11), text_color=MUTED).pack(anchor="w", pady=(3, 0))

        box_card = self.card(win)
        box_card.pack(fill="both", expand=True, padx=24, pady=(0, 12))
        box = ctk.CTkTextbox(box_card, font=("Consolas", 12), corner_radius=12, fg_color="#FAFBFD", border_width=0)
        box.pack(fill="both", expand=True, padx=12, pady=12)
        lines_text = [
            f"Người thuê: {b['tenant_names'] or '-'}", f"Trạng thái: {b['status']}", "─" * 49,
            f"Tiền nhà                 {money(b['rent']):>18}",
            f"Điện: {b['electricity_units']:g} kWh x {money(b['electricity_rate'])}",
            f"                           {money(b['electricity_amount']):>18}",
            f"Nước: {b['water_units']:g} m³ x {money(b['water_rate'])}",
            f"                           {money(b['water_amount']):>18}",
        ]
        for item in self.bill_cost_items(b):
            lines_text.append(f"{str(item.get('name','Chi phí'))[:23]:<23} {money(item.get('amount',0)):>18}")
        lines_text += ["═" * 49, f"TỔNG CỘNG                {money(b['total']):>18}", "", f"Ngày tạo: {b['created_at']}", f"Ngày thanh toán: {b['paid_at'] or '-'}"]
        payload = self.bill_payload(bill_id)
        if payload and payload.get("payment"):
            pay = payload["payment"]
            lines_text += ["", "THANH TOÁN QR", f"Ngân hàng: {pay.get('bank_name') or pay.get('bank_bin')}", f"STK: {pay.get('account_no')}", f"Nội dung: {pay.get('note')}"]
        box.insert("1.0", "\n".join(lines_text)); box.configure(state="disabled")

        buttons = ctk.CTkFrame(win, fg_color="transparent")
        buttons.pack(fill="x", padx=24, pady=(0, 20))
        if payload and payload.get("payment"):
            ctk.CTkButton(buttons, text="Xem QR", height=40, corner_radius=11, fg_color="#EAF8F2", hover_color="#DDF3E9", text_color=GREEN,
                          command=lambda: self.preview_payment_qr(bill_id)).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ctk.CTkButton(buttons, text="Xuất PDF", height=40, corner_radius=11, fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                      command=lambda: self.export_bill_pdf(bill_id)).pack(side="left", fill="x", expand=True, padx=5)
        ctk.CTkButton(buttons, text="Đóng", height=40, corner_radius=11, fg_color="#EEF1F6", hover_color="#E4E8EF", text_color="#4D5D72",
                      command=win.destroy).pack(side="left", fill="x", expand=True, padx=(5, 0))

    def preview_payment_qr(self, bill_id):
        payload = self.bill_payload(bill_id)
        payment = payload.get("payment") if payload else None
        if not payment:
            messagebox.showinfo("Chưa cài QR", "Hãy vào Cài đặt / QR để nhập tài khoản nhận tiền.")
            return
        url = build_vietqr_url(payment.get("bank_bin"), payment.get("account_no"), payload.get("total", 0), payment.get("note", ""), payment.get("account_name", ""), "compact2")
        if not url:
            messagebox.showinfo("Chưa cài QR", "Thông tin ngân hàng chưa đầy đủ.")
            return
        webbrowser.open(url)
    def export_selected_pdf(self, tree):
        if not tree.selection(): messagebox.showinfo("Chọn hóa đơn", "Hãy chọn một hóa đơn để xuất PDF."); return
        self.export_bill_pdf(int(tree.selection()[0]))

    def export_bill_pdf(self, bill_id):
        payload = self.bill_payload(bill_id)
        if not payload: return
        safe_building = "".join(ch for ch in payload["building_name"] if ch.isalnum() or ch in "-_ ").strip().replace(" ", "_")
        safe_room = "".join(ch for ch in payload["room_code"] if ch.isalnum() or ch in "-_")
        filename = f"hoa_don_{payload['month']}_{safe_building}_{safe_room}.pdf"
        path = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF", "*.pdf")], initialfile=filename)
        if not path: return
        try:
            export_invoice_pdf(payload, path)
            messagebox.showinfo("Đã xuất PDF", f"Đã lưu hóa đơn:\n{path}")
        except Exception as e:
            messagebox.showerror("Lỗi xuất PDF", f"Không thể tạo PDF:\n{e}")

    def export_history_csv(self, tree):
        rows = tree.get_children()
        if not rows: messagebox.showinfo("Không có dữ liệu", "Không có hóa đơn trong danh sách hiện tại."); return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")], initialfile=f"hoa_don_{current_month()}.csv")
        if not path: return
        headers = [tree.heading(c)["text"] for c in tree["columns"]]
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f); writer.writerow(headers)
            for iid in rows: writer.writerow(tree.item(iid, "values"))
        messagebox.showinfo("Đã xuất", f"Đã lưu file:\n{path}")

    # ---------------- Settings ----------------
    def show_settings(self):
        self.select_nav("settings"); self.clear_content()
        self.header("Cài đặt", "Thông tin nhà trọ, đơn giá mặc định và QR nhận tiền")
        outer = ctk.CTkScrollableFrame(self.content, fg_color="transparent", corner_radius=0)
        outer.grid(row=1, column=0, sticky="nsew", padx=30, pady=(6, 24))

        general = self.card(outer)
        general.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(general, text="Thông tin chung", font=ctk.CTkFont(size=17, weight="bold"), text_color=TEXT).pack(anchor="w", padx=20, pady=(18, 2))
        ctk.CTkLabel(general, text="Các giá trị này được dùng khi tạo phòng và in hóa đơn.", font=ctk.CTkFont(size=10), text_color=MUTED).pack(anchor="w", padx=20, pady=(0, 10))
        inner = ctk.CTkFrame(general, fg_color="transparent")
        inner.pack(fill="x", padx=20, pady=(0, 18)); inner.grid_columnconfigure(1, weight=1)
        fields = [
            ("property_name", "Tên nhà trọ / đơn vị"), ("owner_phone", "Số điện thoại chủ trọ"),
            ("default_electricity_rate", "Giá điện mặc định / kWh"), ("default_water_rate", "Giá nước mặc định / m³"),
            ("default_service_fee", "Phí dịch vụ mặc định khi tạo phòng"), ("default_trash_fee", "Phí rác mặc định khi tạo phòng"),
        ]
        entries = {}
        for i, (key, label) in enumerate(fields):
            ctk.CTkLabel(inner, text=label, font=ctk.CTkFont(size=12, weight="bold"), text_color="#53647A").grid(row=i, column=0, sticky="w", padx=(0, 20), pady=8)
            e = ctk.CTkEntry(inner, height=40, corner_radius=10, border_color=BORDER)
            e.grid(row=i, column=1, sticky="ew", pady=8); e.insert(0, self.db.get_setting(key)); entries[key] = e

        qr_card = self.card(outer)
        qr_card.pack(fill="x", pady=(0, 14))
        head = ctk.CTkFrame(qr_card, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(18, 4))
        ctk.CTkLabel(head, text="QR nhận tiền trên hóa đơn", font=ctk.CTkFont(size=17, weight="bold"), text_color=TEXT).pack(side="left")
        qr_switch = ctk.CTkSwitch(head, text="Bật QR", progress_color=PRIMARY)
        qr_switch.pack(side="right")
        if self.db.get_setting("payment_qr_enabled", "1") == "1": qr_switch.select()
        ctk.CTkLabel(qr_card, text="Khi xuất PDF, app tự tạo VietQR đúng số tiền và nội dung của từng phòng.", font=ctk.CTkFont(size=10), text_color=MUTED).pack(anchor="w", padx=20, pady=(0, 12))

        qf = ctk.CTkFrame(qr_card, fg_color="transparent")
        qf.pack(fill="x", padx=20, pady=(0, 18)); qf.grid_columnconfigure(1, weight=1)
        bank_map = {f"{name}  •  {bank_bin}": (name, bank_bin) for name, bank_bin in COMMON_BANKS}
        current_bin = self.db.get_setting("payment_bank_bin", "").strip()
        current_name = self.db.get_setting("payment_bank_name", "").strip()
        initial_bank = next((label for label, pair in bank_map.items() if pair[1] == current_bin), "")
        if not initial_bank and current_bin:
            initial_bank = f"{current_name or 'Ngân hàng khác'}  •  {current_bin}"
            bank_map[initial_bank] = (current_name or "Ngân hàng khác", current_bin)

        ctk.CTkLabel(qf, text="Ngân hàng nhận tiền", font=ctk.CTkFont(size=12, weight="bold"), text_color="#53647A").grid(row=0, column=0, sticky="w", padx=(0, 20), pady=8)
        bank_combo = ctk.CTkComboBox(qf, values=list(bank_map.keys()), height=40, corner_radius=10, state="readonly")
        bank_combo.grid(row=0, column=1, sticky="ew", pady=8)
        if initial_bank: bank_combo.set(initial_bank)
        else: bank_combo.set("Chọn ngân hàng")
        refresh_btn = ctk.CTkButton(qf, text="Cập nhật danh sách", width=122, height=36, corner_radius=10, fg_color="#F1F4F8", hover_color="#E7ECF3", text_color="#596A80")
        refresh_btn.grid(row=0, column=2, padx=(8, 0))

        ctk.CTkLabel(qf, text="BIN ngân hàng", font=ctk.CTkFont(size=12, weight="bold"), text_color="#53647A").grid(row=1, column=0, sticky="w", padx=(0, 20), pady=8)
        bank_bin_entry = ctk.CTkEntry(qf, height=40, corner_radius=10, border_color=BORDER, placeholder_text="Ví dụ 970436")
        bank_bin_entry.grid(row=1, column=1, sticky="ew", pady=8); bank_bin_entry.insert(0, current_bin)
        ctk.CTkLabel(qf, text="Dùng khi ngân hàng chưa có trong danh sách", font=ctk.CTkFont(size=9), text_color=MUTED).grid(row=1, column=2, sticky="w", padx=(8,0))

        qr_entries = {}
        for row_index, (key, label, placeholder) in enumerate([
            ("payment_account_no", "Số tài khoản", "Số tài khoản nhận tiền"),
            ("payment_account_name", "Tên chủ tài khoản", "Ví dụ NGUYEN VAN A"),
            ("payment_note_prefix", "Nội dung chuyển khoản", "Ví dụ TIEN TRO"),
        ], start=2):
            ctk.CTkLabel(qf, text=label, font=ctk.CTkFont(size=12, weight="bold"), text_color="#53647A").grid(row=row_index, column=0, sticky="w", padx=(0, 20), pady=8)
            e = ctk.CTkEntry(qf, height=40, corner_radius=10, border_color=BORDER, placeholder_text=placeholder)
            e.grid(row=row_index, column=1, columnspan=2, sticky="ew", pady=8); e.insert(0, self.db.get_setting(key)); qr_entries[key] = e

        def on_bank_change(choice):
            pair = bank_map.get(choice)
            if pair:
                bank_bin_entry.delete(0, "end"); bank_bin_entry.insert(0, pair[1])

        bank_combo.configure(command=on_bank_change)

        def refresh_banks():
            refresh_btn.configure(text="Đang tải...", state="disabled")
            def worker():
                rows = fetch_vietqr_banks(timeout=5)
                def apply_rows():
                    if not refresh_btn.winfo_exists(): return
                    bank_map.clear()
                    for name, bank_bin in rows:
                        bank_map[f"{name}  •  {bank_bin}"] = (name, bank_bin)
                    bank_combo.configure(values=list(bank_map.keys()))
                    refresh_btn.configure(text="Đã cập nhật", state="normal")
                    self.after(1200, lambda: refresh_btn.configure(text="Cập nhật danh sách") if refresh_btn.winfo_exists() else None)
                self.after(0, apply_rows)
            threading.Thread(target=worker, daemon=True).start()
        refresh_btn.configure(command=refresh_banks)

        def save_all():
            for key, e in entries.items(): self.db.set_setting(key, e.get().strip())
            selected = bank_map.get(bank_combo.get())
            bank_name = selected[0] if selected else self.db.get_setting("payment_bank_name", "")
            self.db.set_setting("payment_bank_name", bank_name)
            self.db.set_setting("payment_bank_bin", bank_bin_entry.get().strip())
            for key, e in qr_entries.items(): self.db.set_setting(key, e.get().strip())
            self.db.set_setting("payment_qr_enabled", "1" if qr_switch.get() else "0")
            messagebox.showinfo("Đã lưu", "Đã lưu cài đặt. Hóa đơn PDF mới sẽ dùng thông tin QR này.")

        actions = ctk.CTkFrame(outer, fg_color="transparent")
        actions.pack(fill="x", pady=(2, 0))
        ctk.CTkButton(actions, text="Sao lưu database", width=160, height=42, corner_radius=11, fg_color="#EEF1F6", hover_color="#E4E8EF", text_color="#4D5D72", command=self.backup_database).pack(side="left")
        ctk.CTkButton(actions, text="Lưu cài đặt", width=160, height=42, corner_radius=11, fg_color=PRIMARY, hover_color=PRIMARY_HOVER, command=save_all).pack(side="right")
    def backup_database(self):
        path = filedialog.asksaveasfilename(defaultextension=".db", filetypes=[("SQLite Database", "*.db")], initialfile=f"nhatro_backup_{datetime.now().strftime('%Y%m%d_%H%M')}.db")
        if not path: return
        dest = sqlite3.connect(path); self.db.conn.backup(dest); dest.close(); messagebox.showinfo("Đã sao lưu", f"Database đã được sao lưu tại:\n{path}")


if __name__ == "__main__":
    app = App()
    app.mainloop()
