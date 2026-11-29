import unittest
from pathlib import Path

from eval import run_qa_eval

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class QaCheckerTests(unittest.TestCase):
    def test_term_matching_ignores_accents_and_case(self):
        normalized = run_qa_eval.normalize("A VIGÊNCIA é de 12 meses.")

        self.assertTrue(run_qa_eval.contains_term(normalized, "vigência"))
        self.assertTrue(run_qa_eval.contains_term(normalized, "12 meses"))

    def test_term_matching_requires_whole_word(self):
        normalized = run_qa_eval.normalize("É um caso simples, com multa de 120%.")

        self.assertFalse(run_qa_eval.contains_term(normalized, "sim"))
        self.assertFalse(run_qa_eval.contains_term(normalized, "20%"))

    def test_trailing_asterisk_accepts_word_continuation(self):
        normalized = run_qa_eval.normalize("O contrato renova automaticamente.")

        self.assertTrue(run_qa_eval.contains_term(normalized, "automátic*"))
        self.assertFalse(run_qa_eval.contains_term(normalized, "automátic"))

    def test_declares_not_found(self):
        self.assertTrue(run_qa_eval.declares_not_found("Não. Não foi identificada cláusula de multa."))
        self.assertTrue(run_qa_eval.declares_not_found("O documento não especifica o número de anos."))
        self.assertFalse(run_qa_eval.declares_not_found("A multa é de 10% do valor mensal."))

    def test_answer_starting_with_yes_never_counts_as_not_found(self):
        answer = "Sim. Foi identificada cláusula de multa: Não há multa contratual expressa."

        self.assertFalse(run_qa_eval.declares_not_found(answer))

    def test_check_answer_requires_every_group(self):
        question = {"expected_all": [["NovaLex"], ["AlphaTech"]]}

        self.assertEqual(run_qa_eval.check_answer(question, "Partes: NovaLex e AlphaTech."), [])
        self.assertEqual(len(run_qa_eval.check_answer(question, "Partes: NovaLex.")), 1)

    def test_check_answer_rejects_forbidden_terms(self):
        question = {"expected_all": [["segur*"]], "forbidden": ["não foi identificad*"]}

        problems = run_qa_eval.check_answer(question, "Não foi identificada regra de descarte seguro.")

        self.assertEqual(len(problems), 1)

    def test_check_answer_for_absent_information(self):
        question = {"expect_not_found": True}

        self.assertEqual(run_qa_eval.check_answer(question, "O foro não foi identificado no documento."), [])
        self.assertEqual(len(run_qa_eval.check_answer(question, "O foro é o de São Paulo.")), 1)


class QaGabaritoTests(unittest.TestCase):
    def setUp(self):
        self.documents = run_qa_eval.load_qa_gabarito()
        self.questions = [q for d in self.documents for q in d["questions"]]

    def test_documents_exist_and_are_synthetic(self):
        for document in self.documents:
            self.assertTrue((PROJECT_ROOT / document["file_path"]).exists(), document["file_path"])
            self.assertNotIn("base_publica_ampliada", document["file_path"])

    def test_question_ids_are_unique_and_categories_valid(self):
        ids = [q["id"] for q in self.questions]

        self.assertEqual(len(ids), len(set(ids)))
        for question in self.questions:
            self.assertIn(question["category"], run_qa_eval.CATEGORIES)

    def test_each_question_has_exactly_one_kind_of_expectation(self):
        for question in self.questions:
            has_terms = bool(question.get("expected_all"))
            expects_absence = bool(question.get("expect_not_found"))
            self.assertNotEqual(has_terms, expects_absence, question["id"])


if __name__ == "__main__":
    unittest.main()
