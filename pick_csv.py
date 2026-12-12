"""Open the local CSV picker in a separate process and return its selection."""

import json
import sys
from pathlib import Path
from tkinter import Tk, filedialog


def main():
    root = Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        selected = filedialog.askopenfilename(
            parent=root, title="plotAKTA — Choose CSV files", initialdir=sys.argv[1],
            filetypes=[("CSV files", "*.csv *.CSV")], multiple="--multiple" in sys.argv,
        )
        if isinstance(selected, str):
            selected = [selected] if selected else []
        print(json.dumps([str(Path(p).resolve()) for p in selected]))
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
