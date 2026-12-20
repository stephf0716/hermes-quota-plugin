"""Quota display setting: show "% used" instead of "% left".

Real `desktop/plugin.js` through `tests/widget_monitor_renderer.cjs`, fed the
SYNTHETIC payload from test_widget_monitor (work session 96% used, weekly 40%,
home session 10%). The setting is display only: ranking, tones and alerts stay
on remaining capacity in both modes.
"""
import re
import unittest

from test_widget_monitor import quota_payload, run, snapshot
from widget_harness import nodes, text, tooltip_text

USED = {'quotaDisplay': 'used'}


def render(component, storage=None):
    return run(component=component, data=quota_payload(), monitor=snapshot(), storage=storage or {})


def values(tree):
    return re.findall(r'\d+% (?:left|used)', text(tree))


def bar_widths(tree):
    """Filled widths of the thin window bars (the inner span of WindowBar)."""
    out = []
    for n in nodes(tree):
        style = n.get('props', {}).get('style') or {}
        if isinstance(style, dict) and style.get('borderRadius') == 2 and str(style.get('width', '')).endswith('%'):
            out.append(style['width'])
    return out


class QuotaDisplayTest(unittest.TestCase):
    def test_default_is_left_and_unchanged(self):
        pane = render('pane')
        self.assertIn('4% left', values(pane['tree']))
        self.assertNotIn('used', ' '.join(values(pane['tree'])))
        self.assertIn('lowest 4% left', text(pane['tree']))

    def test_used_mode_pane_rows_and_bars(self):
        pane = render('pane', USED)
        shown = values(pane['tree'])
        self.assertIn('96% used', shown)
        self.assertIn('40% used', shown)
        self.assertNotIn('4% left', shown)
        self.assertIn('highest 96% used', text(pane['tree']))
        # Bars fill with usage in used mode, with remaining in the default.
        self.assertIn('96%', bar_widths(pane['tree']))
        self.assertIn('4%', bar_widths(render('pane')['tree']))

    def test_used_mode_status_bar_chips_and_tip(self):
        for mode in ('all', 'worst'):
            sb = render('status', {**USED, 'statusbarMode': mode})
            chip = text(sb['tree'])
            self.assertRegex(chip, r'\b96%')
            self.assertNotRegex(chip, r'\b4%')
        tip = tooltip_text(render('status', {**USED, 'statusbarMode': 'worst'})['tree'])
        self.assertIn('Current session · 96% used', tip)
        self.assertIn('Weekly · 40% used', tip)

    def test_ranking_and_tone_stay_on_remaining(self):
        # The same window (work session, 4% left) is the worst one in both
        # modes, and it keeps its red tone; only the number flips.
        left = render('status', {'statusbarMode': 'worst'})
        used = render('status', {**USED, 'statusbarMode': 'worst'})
        self.assertIn('Anthropic · work 4%', text(left['tree']))
        self.assertIn('Anthropic · work 96%', text(used['tree']))
        out = run(expr='[toneForRemaining(remainingPct({used_percent: 96})), (applyStoredQuotaDisplay(), shownPct(4))]',
                  storage=USED)
        self.assertEqual(out['value'], ['bad', 96])

    def test_helpers_and_codex_edges(self):
        expr = '[shownPct(null), shownPct(0), shownPct(100), codexValue(0), codexValue(0.4), codexValue(37), valueWord("5%")]'
        self.assertEqual(run(expr=expr)['value'], [None, 0, 100, 'limit reached', '<1%', '37%', '5% left'])
        self.assertEqual(run(expr=f'(applyStoredQuotaDisplay(), {expr})', storage=USED)['value'],
                         [None, 100, 0, 'limit reached', '>99%', '63%', '5% used'])

    def test_unknown_stored_value_falls_back_to_left(self):
        out = run(expr='(applyStoredQuotaDisplay(), quotaDisplayAtom.get())', storage={'quotaDisplay': 'bogus'})
        self.assertEqual(out['value'], 'left')

    def test_settings_control_persists(self):
        settings = text(render('settings')['tree'])
        self.assertIn('Show quota as', settings)
        # First setting on the screen, above the status-bar group.
        self.assertLess(settings.index('Show quota as'), settings.index('Show status bar indicator'))
        self.assertEqual(settings.count('Show quota as'), 1)
        out = run(expr='(setQuotaDisplay("used"), quotaDisplayAtom.get())')
        self.assertEqual(out['value'], 'used')
        self.assertEqual(out['storage']['quotaDisplay'], 'used')


if __name__ == '__main__':
    unittest.main()
