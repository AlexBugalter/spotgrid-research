import unittest
from pathlib import Path


ROOT=Path(__file__).resolve().parents[1]


class OptionalOptimizationUiTests(unittest.TestCase):
    def test_optimizer_exposes_opt_in_controls_and_fidelity_guard(self):
        html=(ROOT/'app'/'static'/'index.html').read_text(encoding='utf-8')
        for element_id in ('optimizeTrigger','optTriggerMin','optimizeTakeProfit','optimizeStopLoss',
                           'optimizeSellOnStop','optimizeTrailingUp'):
            self.assertIn(f'id="{element_id}"',html)
        self.assertIn('Trailing Up пока недоступен для точной оптимизации',html)

    def test_search_method_is_visible_before_parameter_ranges(self):
        html=(ROOT/'app'/'static'/'index.html').read_text(encoding='utf-8')
        tab=html.index('id="tab-optimization"')
        search=html.index('id="searchMethod"',tab)
        ranges=html.index('class="range-table"',tab)
        self.assertLess(search,ranges, 'Optimization method selector should appear before the long parameter form')
        self.assertIn('value="genetic">Генетический алгоритм',html[search:search+400])

    def test_ui_builds_dynamic_ranges_and_displays_candidate_options(self):
        javascript=(ROOT/'app'/'static'/'research.js').read_text(encoding='utf-8')
        self.assertIn("result[key]={min:",javascript)
        self.assertIn("OPTIONAL_PRICE_AXES",javascript)
        self.assertIn("result.sell_all_on_stop=true",javascript)
        self.assertIn('formatCandidateOptions(p)',javascript)


if __name__=='__main__':unittest.main()
