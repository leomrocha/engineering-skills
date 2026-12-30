"""Test of the limit inventory. It reads the product code only and builds no knowledge base."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.benchmark.suites import limits  # noqa: E402


class LimitInventory(unittest.TestCase):
    def test_inventory_names_each_default_limit_of_the_search(self):
        names = {row['name'] for row in limits.declared_limits() if row['file'] == 'kb/catalog_search.py'}
        self.assertLessEqual({'SEARCH_DEFAULT', 'REFERENCE_DEFAULT', 'INVENTORY_DEFAULT'}, names)
        self.assertIn('SEARCH_WIRE_LIMIT', names)


if __name__ == '__main__':
    unittest.main()
