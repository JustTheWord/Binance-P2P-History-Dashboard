import json
import logging
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(APP_DIR))

from payment_filters import (  # noqa: E402
    ALL_METHODS_VALUE,
    build_search_data,
    dropdown_options,
    load_filter_state,
    load_method_catalog,
    record_observed_methods,
    save_filter_state,
)
from run import Request, build_side_request_config  # noqa: E402


class QuietLogger:
    def get_logger(self, name):
        return logging.getLogger(name)


class PaymentFilterTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)
        self.catalog_path = self.directory / 'payment_methods.json'
        self.state_path = self.directory / 'payment_filters.json'

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_missing_state_defaults_to_all_and_removes_pay_types(self):
        state = load_filter_state(self.state_path, self.catalog_path)
        payload = build_search_data(
            {'asset': 'USDT', 'payTypes': ['legacy-method']},
            state['buy'],
            load_method_catalog(self.catalog_path)['buy'],
        )

        self.assertEqual(state, {
            'asset': 'USDT',
            'fiat': 'UAH',
            'buy': None,
            'sell': None,
        })
        self.assertEqual(payload, {'asset': 'USDT'})

    def test_catalog_uses_only_advertisement_trade_methods(self):
        record_observed_methods(
            'buy',
            [
                {'adv': {'tradeMethods': [{'identifier': 'ObservedBank'}, {'identifier': 'ObservedWallet'}]}},
                {'adv': {'tradeMethods': [{'identifier': 'ObservedBank'}]}},
                {'tradeMethods': [{'identifier': 'NotFromAnAdvertisement'}]},
            ],
            self.catalog_path,
        )
        catalog = load_method_catalog(self.catalog_path)

        self.assertEqual(catalog['buy'], ['ObservedBank', 'ObservedWallet'])
        self.assertEqual(catalog['sell'], [])
        self.assertEqual(
            [option['value'] for option in dropdown_options('buy', catalog)],
            [ALL_METHODS_VALUE, 'ObservedBank', 'ObservedWallet'],
        )

    def test_catalog_is_scoped_to_pair(self):
        record_observed_methods(
            'buy',
            [{'adv': {'tradeMethods': [{'identifier': 'DollarBank'}]}}],
            self.catalog_path,
            asset='BTC',
            fiat='USD',
        )

        self.assertEqual(load_method_catalog(self.catalog_path, 'BTC', 'USD')['buy'], ['DollarBank'])
        self.assertEqual(load_method_catalog(self.catalog_path, 'USDT', 'UAH')['buy'], [])

    def test_runtime_settings_persist_pair_and_methods(self):
        settings = save_filter_state(
            {'asset': 'btc', 'fiat': 'usd', 'buy': None, 'sell': None},
            self.state_path,
            self.catalog_path,
        )

        self.assertEqual(settings, {
            'asset': 'BTC',
            'fiat': 'USD',
            'buy': None,
            'sell': None,
        })
        self.assertEqual(
            load_filter_state(self.state_path, self.catalog_path),
            settings,
        )

    def test_collector_request_config_uses_runtime_pair_without_mutating_config(self):
        config = {
            'buy': {'data': {'tradeType': 'BUY', 'asset': 'USDT', 'fiat': 'UAH'}, 'monthOrderCount': 10},
            'sell': {'data': {'tradeType': 'SELL', 'asset': 'USDT', 'fiat': 'UAH'}, 'monthOrderCount': 20},
        }
        settings = {'asset': 'BTC', 'fiat': 'USD'}

        request_config = build_side_request_config(config, 'sell', settings)

        self.assertEqual(request_config['data'], {
            'tradeType': 'SELL',
            'asset': 'BTC',
            'fiat': 'USD',
        })
        self.assertEqual(request_config['monthOrderCount'], 20)
        self.assertEqual(config['sell']['data']['asset'], 'USDT')

    def test_saved_selection_reaches_collector_request_payload(self):
        catalog = record_observed_methods(
            'buy',
            [{'adv': {'tradeMethods': [{'identifier': 'ObservedBank'}]}}],
            self.catalog_path,
        )
        catalog = record_observed_methods(
            'sell',
            [{'adv': {'tradeMethods': [{'identifier': 'ObservedWallet'}]}}],
            self.catalog_path,
        )
        save_filter_state(
            {'buy': 'ObservedBank', 'sell': 'ObservedWallet'},
            self.state_path,
            self.catalog_path,
        )
        state = load_filter_state(self.state_path, self.catalog_path)
        buy_request = Request(
            {'data': {'tradeType': 'BUY', 'asset': 'USDT', 'payTypes': ['legacy-method']}},
            {},
            QuietLogger(),
            selected_method=state['buy'],
            available_methods=catalog['buy'],
        )
        sell_request = Request(
            {'data': {'tradeType': 'SELL', 'asset': 'USDT', 'payTypes': ['legacy-method']}},
            {},
            QuietLogger(),
            selected_method=state['sell'],
            available_methods=catalog['sell'],
        )

        self.assertEqual(buy_request._data['payTypes'], ['ObservedBank'])
        self.assertEqual(sell_request._data['payTypes'], ['ObservedWallet'])

    def test_unknown_selection_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Unknown buy payment method'):
            save_filter_state(
                {'buy': 'UnobservedBank', 'sell': None},
                self.state_path,
                self.catalog_path,
            )

        with self.assertRaisesRegex(ValueError, 'not observed'):
            build_search_data({'tradeType': 'BUY'}, 'UnobservedBank', [])

    def test_collector_process_reads_dashboard_selection(self):
        record_observed_methods(
            'buy',
            [{'adv': {'tradeMethods': [{'identifier': 'ObservedBank'}]}}],
            self.catalog_path,
            asset='BTC',
            fiat='USD',
        )
        save_filter_state(
            {'asset': 'BTC', 'fiat': 'USD', 'buy': 'ObservedBank', 'sell': None},
            self.state_path,
            self.catalog_path,
        )
        script = """
import json
import logging
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from payment_filters import load_filter_state, load_method_catalog
from run import Request, build_side_request_config
state = load_filter_state(Path(sys.argv[2]), Path(sys.argv[3]))
catalog = load_method_catalog(Path(sys.argv[3]), state['asset'], state['fiat'])
config = {'buy': {'data': {'tradeType': 'BUY', 'asset': 'USDT', 'fiat': 'UAH'}}}
request = Request(
    build_side_request_config(config, 'buy', state),
    {},
    type('LoggerStub', (), {'get_logger': lambda self, name: logging.getLogger(name)})(),
    selected_method=state['buy'],
    available_methods=catalog['buy'],
)
print(json.dumps(request._data))
"""
        env = os.environ.copy()
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        result = subprocess.run(
            [
                sys.executable,
                '-c',
                script,
                str(APP_DIR),
                str(self.state_path),
                str(self.catalog_path),
            ],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )

        self.assertEqual(json.loads(result.stdout), {
            'tradeType': 'BUY',
            'asset': 'BTC',
            'fiat': 'USD',
            'payTypes': ['ObservedBank'],
        })


if __name__ == '__main__':
    unittest.main()
