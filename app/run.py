from copy import deepcopy
import socket
import requests
from requests.exceptions import ConnectionError, Timeout
import json
from datetime import datetime as dt
import time
from pathlib import Path
from typing import Dict, Any
from objects import Advertisement, CSV, Logger # type: ignore
from payment_filters import (
    DEFAULT_ASSET,
    DEFAULT_FIAT,
    build_search_data,
    load_filter_state,
    load_method_catalog,
    record_observed_methods,
)


def build_side_request_config(config: dict, side: str, runtime_settings: dict) -> dict:
    request_config = deepcopy(config[side])
    request_config['data']['asset'] = runtime_settings['asset']
    request_config['data']['fiat'] = runtime_settings['fiat']
    return request_config

class Request:

    _url = 'https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search'

    def __init__(self,
                 request_config: Dict[str, Any],
                 headers: Dict[str, Any],
                 logger: Logger,
                 selected_method: str | None = None,
                 available_methods: list[str] | None = None):

        self._config = request_config
        self.trade_type = request_config['data']['tradeType'].lower()
        self.asset = request_config['data'].get('asset', DEFAULT_ASSET)
        self.fiat = request_config['data'].get('fiat', DEFAULT_FIAT)
        if available_methods is None:
            available_methods = load_method_catalog(asset=self.asset, fiat=self.fiat)[self.trade_type]
        self._data = build_search_data(
            request_config['data'],
            selected_method,
            available_methods,
        )
        transport_headers = {'content-length', 'connection', 'host', 'te', 'transfer-encoding'}
        self._headers = {
            name: value
            for name, value in headers.items()
            if name.lower() not in transport_headers
        }

        self.logger = logger.get_logger(f'Request{self.trade_type.capitalize()}')


    def request(self):
        self.logger.info("Requesting data from Binance")
        request_time = dt.now().strftime("%d.%m.%y %H:%M:%S")
        r = requests.post(self._url, headers=self._headers, json=self._data, timeout=30)

        if not r.ok:
            self.logger.error("Request failed")
            return None

        else:
            self.logger.info("Request successful")

            adv_data = json.loads(r.text)['data']
            if not isinstance(adv_data, list):
                raise ValueError("Binance response data must be a list")
            record_observed_methods(
                self.trade_type,
                adv_data,
                asset=self.asset,
                fiat=self.fiat,
            )
            valid_advs = []

            for row in adv_data:

                adv = row['adv']
                advertiser = row['advertiser']

                if float(advertiser['monthFinishRate']) < self._config['monthFinishRate'] or\
                        int(advertiser['monthOrderCount']) < self._config['monthOrderCount'] or\
                        float(adv['surplusAmount']) < self._config['surplusAmount'] or\
                        float(adv['minSingleTransAmount']) > self._config['minSingleTransAmount']:

                    """Not interested in such advertisements"""
                    continue

                valid_advs.append(

                    Advertisement(float(adv['price']),
                                  float(adv['surplusAmount']),
                                  float(adv['minSingleTransAmount']),
                                  float(adv['dynamicMaxSingleTransAmount']),
                                  [method['identifier'] for method in adv['tradeMethods']],

                                  advertiser['userNo'],
                                  advertiser['userType'],
                                  advertiser['nickName'],
                                  float(advertiser['monthFinishRate']),
                                  int(advertiser['monthOrderCount']))
                )

            if not valid_advs:
                self.logger.info("No valid advertising found")

            else:
                """All data will be saved in the data folder according to the date"""
                filename = (
                    request_time.split(' ')[0] + '_' + self.trade_type + '_' +
                    self.asset + '_' + self.fiat + '.csv'
                )
                data_path = Path(__file__).resolve().parent.parent / 'data' / filename
                csv = CSV(time=request_time, filename=str(data_path))
                success = csv.write(valid_advs)
                self.logger.info("Data written to file") if success else self.logger.error("Data writing failed")


if "__main__" == __name__:

    with open('../config.json', 'r') as conf:
        config = json.load(conf)

    log = Logger()
    main_logger = log.get_logger('Main')
    """Variable to restart the program if the connection is lost"""
    tries = 0

    while True:
        try:
            default_asset = config['buy']['data'].get('asset', DEFAULT_ASSET)
            default_fiat = config['buy']['data'].get('fiat', DEFAULT_FIAT)
            filter_state = load_filter_state(
                default_asset=default_asset,
                default_fiat=default_fiat,
            )
            method_catalog = load_method_catalog(
                asset=filter_state['asset'],
                fiat=filter_state['fiat'],
            )

            request = Request(
                build_side_request_config(config, 'buy', filter_state), config['headers'], log,
                selected_method=filter_state['buy'],
                available_methods=method_catalog['buy'],
            )
            request.request()
            main_logger.info("--------------------")

            request = Request(
                build_side_request_config(config, 'sell', filter_state), config['headers'], log,
                selected_method=filter_state['sell'],
                available_methods=method_catalog['sell'],
            )
            request.request()
            main_logger.info("--------------------")
            time.sleep(28)

        except (ConnectionError, Timeout, socket.gaierror) as err:
            tries += 1
            wait = 2 ** tries # exponential backoff
            main_logger.error(f"Request error: {err}. Waiting {wait} seconds")

            if tries > 8:
                main_logger.error("Too many connection errors. Exiting")
                raise err

            else:
                time.sleep(wait)
                continue

        except KeyboardInterrupt:
            main_logger.info("--------------------")
            main_logger.info("Program stopped by user")
            break
