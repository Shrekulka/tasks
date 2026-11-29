"""Точка входа без установки пакета: python run.py --csv data/posts.csv --out out"""
import sys

from cib.cli import main

if __name__ == "__main__":
    sys.exit(main())
