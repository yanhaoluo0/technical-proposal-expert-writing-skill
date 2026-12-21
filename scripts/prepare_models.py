"""Online staging ONLY. Runtime search never calls this utility."""

import argparse
from pathlib import Path
import shutil
import tempfile
import time
import urllib.request
import zipfile

from bid_vectors import MODELS, checksum, files


def download(url, dest, expected):
    if dest.is_file() and checksum(dest) == expected:
        return
    if dest.exists():
        raise ValueError(f"现有文件与清单不符，未覆盖 {dest}")
    for attempt in range(4):
        try:
            with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
                tmp = Path(folder) / "artifact"
                with (
                    urllib.request.urlopen(url, timeout=180) as response,
                    tmp.open("wb") as f,
                ):
                    shutil.copyfileobj(response, f)
                if checksum(tmp) != expected:
                    raise ValueError("下载不完整或模型摘要不符")
                tmp.replace(dest)
                return
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2**attempt)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", type=Path)
    p.add_argument(
        "--verify-only", action="store_true", help="禁用网络，仅校验本地文件"
    )
    p.add_argument("--zip", type=Path)
    args = p.parse_args()
    sources = []
    artifacts = []
    for name, (owner, revision, tok, weight, sha) in MODELS.items():
        path = args.target / name
        url = f"https://huggingface.co/{owner}/{name}"
        if not args.verify_only:
            path.mkdir(parents=True, exist_ok=True)
            for key, digest in (("tokenizer.json", tok), (weight, sha)):
                download(
                    f"{url}/resolve/{revision}/{key}?download=true",
                    path / Path(key).name,
                    digest,
                )
        artifacts.extend(Path(f) for f in files(args.target, name))
        sources.append(
            f"{url}/tree/{revision}\n{tok}  {name}/tokenizer.json\n{sha}  {name}/{Path(weight).name}\n"
        )
        print(name, "OK", flush=True)
    if args.zip:
        with zipfile.ZipFile(args.zip, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for f in artifacts:
                z.write(f, Path("models") / f.relative_to(args.target))
            z.writestr("models/SOURCES.txt", "\n".join(sources))


if __name__ == "__main__":
    main()
