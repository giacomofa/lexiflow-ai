"""
Baixa os documentos públicos reais usados na avaliação (base 'real_publico').

Os PDFs não são versionados: são documentos publicados por órgãos públicos,
mas alguns trazem CPF e endereço de pessoas físicas, e este repositório não
deve republicar esses dados. O gabarito guarda o endereço de origem e o
SHA-256 de cada arquivo, para reconstruir a base e conferir que é a mesma.

Um portal pode recusar o download automatizado ou mudar o arquivo de lugar.
Nesse caso, baixe pelo navegador a partir do campo "source" do gabarito,
salve no caminho indicado em "file_path" e rode com --verificar.

Uso:
    python -m eval.download_base_publica              # baixa o que falta
    python -m eval.download_base_publica --verificar  # só confere o disco
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GABARITO_PATH = Path(__file__).resolve().parent / "gabarito.json"
USER_AGENT = "Mozilla/5.0 (compatible; LexiFlowAI-eval/1.0)"
TIMEOUT_SECONDS = 60
MAX_BYTES = 25 * 1024 * 1024

STATUS_OK = "ok"
STATUS_DOWNLOADED = "baixado"
STATUS_DIFFERENT = "diferente"
STATUS_MISSING = "ausente"
STATUS_ERROR = "erro"


def load_entries() -> list[dict]:
    with open(GABARITO_PATH, encoding="utf-8") as f:
        cases = json.load(f)["cases"]
    return [case for case in cases if case.get("download_url")]


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/pdf,*/*"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("arquivo maior que o limite esperado")
    return data


def process_entry(entry: dict, root: Path = PROJECT_ROOT, fetcher=fetch, only_verify: bool = False) -> tuple[str, str]:
    """Garante um arquivo da base e devolve (situação, explicação)."""
    destination = root / entry["file_path"]

    if destination.exists():
        if sha256_of(destination.read_bytes()) == entry["sha256"]:
            return STATUS_OK, "já está no disco e confere"
        return STATUS_DIFFERENT, "o arquivo no disco não é o mesmo que foi avaliado"

    if only_verify:
        return STATUS_MISSING, "não está no disco"

    try:
        data = fetcher(entry["download_url"])
    except Exception as e:
        return STATUS_ERROR, f"falha no download: {e}"

    if b"%PDF" not in data[:1024]:
        return STATUS_ERROR, "a resposta não é um PDF (o portal pode ter recusado o acesso automatizado)"

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)

    if sha256_of(data) != entry["sha256"]:
        return STATUS_DIFFERENT, "baixado, mas o conteúdo mudou desde a avaliação"
    return STATUS_DOWNLOADED, "baixado e conferido"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Baixa e confere a base pública usada na avaliação.")
    parser.add_argument("--verificar", action="store_true", help="só confere os arquivos locais, sem baixar nada")
    args = parser.parse_args(argv)

    entries = load_entries()
    confirmed = 0

    for entry in entries:
        status, message = process_entry(entry, only_verify=args.verificar)
        print(f"[{status}] {entry['file_path']}: {message}")
        if status in (STATUS_OK, STATUS_DOWNLOADED):
            confirmed += 1
        else:
            print(f"         origem: {entry['source']}")

    print()
    print(f"{confirmed}/{len(entries)} arquivos iguais aos avaliados.")
    return 0 if confirmed == len(entries) else 1


if __name__ == "__main__":
    sys.exit(main())
