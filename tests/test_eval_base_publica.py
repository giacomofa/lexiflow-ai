import hashlib
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from eval import download_base_publica as downloader
from eval import run_eval

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BASE_PUBLICA = "sample_docs/base_publica_ampliada"
CPF_RE = re.compile(r"\d{3}\.\d{3}\.?\d{3} ?- ?\d{2}")
FAKE_PDF = b"%PDF-1.4 conteudo de teste"


def _tracked_files(*paths: str) -> list[str]:
    try:
        completed = subprocess.run(
            ["git", "ls-files", "-z", "--", *paths],
            cwd=PROJECT_ROOT,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        raise unittest.SkipTest("git indisponível ou diretório fora de um repositório")
    return [name for name in completed.stdout.decode("utf-8").split("\0") if name]


def _read_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8", errors="replace")


class RepositoryPrivacyTests(unittest.TestCase):
    """Regressão: PDFs públicos com CPF e endereço de pessoas físicas já foram
    versionados por engano neste repositório."""

    def test_public_base_pdfs_are_not_tracked(self):
        tracked = [name for name in _tracked_files(BASE_PUBLICA) if name.lower().endswith(".pdf")]

        self.assertEqual(tracked, [])

    def test_versioned_samples_and_eval_files_have_no_cpf(self):
        offenders = [
            name
            for name in _tracked_files("sample_docs", "eval")
            if (PROJECT_ROOT / name).is_file() and CPF_RE.search(_read_text(PROJECT_ROOT / name))
        ]

        self.assertEqual(offenders, [])

    def test_every_real_case_can_be_rebuilt(self):
        real_cases = [case for case in run_eval.load_gabarito() if case["basis"] == "real_publico"]

        self.assertTrue(real_cases)
        for case in real_cases:
            self.assertTrue(case["file_path"].startswith(BASE_PUBLICA + "/"), case["id"])
            self.assertTrue(case["download_url"].startswith(("https://", "http://")), case["id"])
            self.assertRegex(case["sha256"], r"^[0-9a-f]{64}$")


class DownloaderTests(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp_dir.name)
        self.entry = {
            "file_path": f"{BASE_PUBLICA}/exemplo.pdf",
            "download_url": "https://exemplo.invalid/exemplo.pdf",
            "sha256": hashlib.sha256(FAKE_PDF).hexdigest(),
        }
        self.destination = self.root / self.entry["file_path"]

    def tearDown(self):
        self._tmp_dir.cleanup()

    def _never_fetch(self, url):
        self.fail("não deveria baixar nada neste cenário")

    def test_downloads_missing_file_and_checks_hash(self):
        status, _ = downloader.process_entry(self.entry, root=self.root, fetcher=lambda url: FAKE_PDF)

        self.assertEqual(status, downloader.STATUS_DOWNLOADED)
        self.assertEqual(self.destination.read_bytes(), FAKE_PDF)

    def test_does_not_save_a_response_that_is_not_a_pdf(self):
        status, _ = downloader.process_entry(
            self.entry, root=self.root, fetcher=lambda url: b"<html>acesso negado</html>"
        )

        self.assertEqual(status, downloader.STATUS_ERROR)
        self.assertFalse(self.destination.exists())

    def test_reports_network_failure_without_raising(self):
        def failing_fetch(url):
            raise OSError("HTTP Error 403: Forbidden")

        status, message = downloader.process_entry(self.entry, root=self.root, fetcher=failing_fetch)

        self.assertEqual(status, downloader.STATUS_ERROR)
        self.assertIn("403", message)

    def test_existing_matching_file_is_not_downloaded_again(self):
        self.destination.parent.mkdir(parents=True)
        self.destination.write_bytes(FAKE_PDF)

        status, _ = downloader.process_entry(self.entry, root=self.root, fetcher=self._never_fetch)

        self.assertEqual(status, downloader.STATUS_OK)

    def test_changed_content_is_flagged(self):
        status, _ = downloader.process_entry(
            self.entry, root=self.root, fetcher=lambda url: FAKE_PDF + b" alterado"
        )

        self.assertEqual(status, downloader.STATUS_DIFFERENT)

    def test_verify_only_never_downloads(self):
        status, _ = downloader.process_entry(
            self.entry, root=self.root, fetcher=self._never_fetch, only_verify=True
        )

        self.assertEqual(status, downloader.STATUS_MISSING)


class RunEvalBehaviorTests(unittest.TestCase):
    def test_cases_without_file_are_separated(self):
        present = {"id": "presente", "file_path": "sample_docs/calibracao/contrato_teste_lexiflow.txt"}
        absent = {"id": "ausente", "file_path": f"{BASE_PUBLICA}/nao_existe.pdf"}

        available, missing = run_eval.split_by_availability([present, absent])

        self.assertEqual(available, [present])
        self.assertEqual(missing, [absent])

    def _evaluate(self, basis: str) -> dict:
        analysis = {
            "document_type": "nda",
            "summary": "Resumo citando uma pessoa",
            "alerts": ["Alerta citando uma pessoa"],
            "needs_review": False,
            "full_analysis": {},
        }
        case = {
            "id": "caso",
            "file_path": "qualquer.pdf",
            "basis": basis,
            "expected": {"document_type": "nda"},
        }
        with mock.patch.object(run_eval, "load_case_text", return_value="texto"), mock.patch.object(
            run_eval, "analyze_document", return_value=analysis
        ):
            return run_eval.evaluate_case(case)

    def test_report_omits_free_text_for_real_documents(self):
        report = self._evaluate("real_publico")

        self.assertTrue(report["passed"])
        self.assertNotIn("uma pessoa", json.dumps(report, ensure_ascii=False))

    def test_report_keeps_free_text_for_synthetic_documents(self):
        report = self._evaluate("sintetico_novalex")

        self.assertEqual(report["summary"], "Resumo citando uma pessoa")


if __name__ == "__main__":
    unittest.main()
