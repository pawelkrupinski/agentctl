"""Answer: yes / no / cannot tell as a value; a truthiness test refuses, so UNKNOWN is never read as either."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_agentctl import A  # noqa: E402


class AnswerTest(unittest.TestCase):
    def test_of_a_successful_read_is_yes_or_no(self):
        self.assertIs(A.Answer.of(True), A.Answer.YES)
        self.assertIs(A.Answer.of(False), A.Answer.NO)

    def test_testing_an_answer_for_truth_raises_for_every_case(self):
        for answer in A.Answer:
            with self.assertRaises(TypeError, msg=answer):
                bool(answer)


if __name__ == "__main__":
    unittest.main()
