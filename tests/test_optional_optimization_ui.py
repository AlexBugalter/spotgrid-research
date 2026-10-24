import unittest
from pathlib import Path


ROOT=Path(__file__).resolve().parents[1]


class OptionalOptimizationUiTests(unittest.TestCase):
    def test_execution_model_is_in_optimization_with_parameter_help(self):
        html=(ROOT/'app'/'static'/'index.html').read_text(encoding='utf-8')
        styles=(ROOT/'app'/'static'/'research.css').read_text(encoding='utf-8')
        optimization=html[html.index('id="tab-optimization"'):html.index('id="tab-volatility"')]
        for element_id in ('executionPath','takerFee','marketSlippage','quoteReserve','baseReserve','finishMode'):
            self.assertIn(f'id="{element_id}"',optimization)
        self.assertNotIn('class="execution-settings"',html[html.index('setup-panel'):])
        self.assertIn('class="parameter-help"',optimization)
        self.assertIn('.parameter-help:hover::after',styles)
        self.assertIn('.parameter-help:focus::after',styles)

    def test_optimizer_controls_explain_their_meaning(self):
        html=(ROOT/'app'/'static'/'index.html').read_text(encoding='utf-8')
        optimization=html[html.index('id="tab-optimization"'):html.index('id="tab-volatility"')]
        for key in ('search-method','search-trials','search-time','search-seed','rank-metric','holdout-part'):
            self.assertIn(f'data-help="{key}"',optimization)

    def test_test_period_and_research_controls_are_inside_optimization(self):
        html=(ROOT/'app'/'static'/'index.html').read_text(encoding='utf-8')
        tab=html.index('id="tab-optimization"')
        end=html.index('id="tab-volatility"',tab)
        optimization=html[tab:end]
        for element_id in ('testStart','testEnd','applyTestPeriod','savedResearch','researchProgress','optimizationResearchControls'):
            self.assertIn(f'id="{element_id}"',optimization)
        self.assertNotIn('id="savedResearch"',html[:tab])
        self.assertNotIn('id="researchProgress"',html[:tab])
        self.assertIn('Выберите продолжительность истории кнопками выше',html)

    def test_price_chart_has_tradingview_style_candle_readout(self):
        html=(ROOT/'app'/'static'/'index.html').read_text(encoding='utf-8')
        javascript=(ROOT/'app'/'static'/'app.js').read_text(encoding='utf-8')
        self.assertIn('id="candleReadout"',html)
        for item in ('plotly_hover','plotly_unhover','candleDelta','candleIntervalLabel'):
            self.assertIn(item,javascript)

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
