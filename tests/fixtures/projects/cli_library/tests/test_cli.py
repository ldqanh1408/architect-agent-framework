import unittest

from metricflow.cli import main
from metricflow.engine import MetricEngine


class CliTests(unittest.TestCase):
    def test_summarize(self) -> None:
        self.assertEqual(MetricEngine().summarize([1.0, 2.0]).total, 3.0)
        self.assertEqual(main(["summarize", "1", "2"]), 0)
