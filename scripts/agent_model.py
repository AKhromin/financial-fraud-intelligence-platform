"""Fetch and verify the opt-in local ranking model. Never replace an existing model."""

import hashlib
import tempfile
from pathlib import Path
from urllib.request import urlopen

MODEL = Path("artifacts/wp8/models/qwen.gguf")
URL = (
    "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/"
    "91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf"
)
SHA256 = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"


def verify(path: Path) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != SHA256:
        raise ValueError(f"Unexpected model checksum at {path}. Refusing to start inference.")


def main() -> None:
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    if MODEL.exists():
        verify(MODEL)
    else:
        print("Downloading Qwen2.5 1.5B Instruct Q4_K_M (1.12 GB)", flush=True)
        with tempfile.TemporaryDirectory(dir=MODEL.parent) as tmp:
            partial = Path(tmp) / "download"
            with urlopen(URL, timeout=90) as source, partial.open("xb") as target:
                while block := source.read(1024 * 1024):
                    target.write(block)
            verify(partial)
            MODEL.hardlink_to(partial)
    print(f"Verified {MODEL} · SHA-256 {SHA256}")


if __name__ == "__main__":
    main()
