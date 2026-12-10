"""Entry point for the packaged Windows app (VXI Recap.exe)."""
import multiprocessing

from recap.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
