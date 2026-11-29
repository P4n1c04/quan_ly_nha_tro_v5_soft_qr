import os
import sys
import traceback
from pathlib import Path

BASE = Path(__file__).resolve().parent
LOG = BASE / "error_log.txt"
os.chdir(BASE)


def show_error(message):
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        messagebox.showerror(
            "Quan Ly Nha Tro - Loi khoi dong",
            "Ung dung khong the khoi dong.\n\n"
            + message
            + "\n\nChi tiet da duoc luu vao error_log.txt trong thu muc ung dung.",
            parent=root,
        )
        root.destroy()
    except Exception:
        pass


def main():
    try:
        from app import App
        app = App()
        app.mainloop()
    except Exception:
        details = traceback.format_exc()
        try:
            LOG.write_text(details, encoding="utf-8")
        except Exception:
            pass
        last = details.strip().splitlines()[-1] if details.strip() else "Unknown error"
        show_error(last)
        raise


if __name__ == "__main__":
    main()
