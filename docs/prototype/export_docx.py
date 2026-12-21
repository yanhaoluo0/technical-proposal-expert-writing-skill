"""兼容原型命令，排版由正式模块维护。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from bid_word import main

if __name__ == "__main__":
    main()
