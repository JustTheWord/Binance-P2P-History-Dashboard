import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / 'data'
FILTER_STATE_PATH = DATA_DIR / 'payment_filters.json'
METHOD_CATALOG_PATH = DATA_DIR / 'payment_methods.json'
SIDES = ('buy', 'sell')
ALL_METHODS_VALUE = '__all__'
DEFAULT_ASSET = 'USDT'
DEFAULT_FIAT = 'UAH'

_write_lock = RLock()


def _read_json(path: Path, default):
    try:
        with path.open(encoding='utf-8') as file:
            return json.load(file)
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f'Cannot read {path.name}: {exc}') from exc


def _write_json_atomically(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(
                mode='w',
                encoding='utf-8',
                dir=path.parent,
                prefix=f'.{path.name}.',
                delete=False) as file:
            temporary_path = Path(file.name)
            json.dump(value, file, ensure_ascii=False, indent=2)
            file.write('\n')
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def validate_currency_code(value: str, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f'{label} must be a currency code')
    code = value.strip().upper()
    if not re.fullmatch(r'[A-Z0-9]{2,20}', code):
        raise ValueError(f'{label} must contain 2-20 letters or digits')
    return code


def _pair_key(asset: str, fiat: str) -> str:
    return f'{validate_currency_code(asset, "Asset")}/{validate_currency_code(fiat, "Fiat")}'


def _validate_pair_catalog(catalog: dict) -> dict:
    if not isinstance(catalog, dict) or set(catalog) - set(SIDES):
        raise ValueError('Payment method catalog must contain only buy and sell lists')

    validated = {}
    for side in SIDES:
        methods = catalog.get(side, [])
        if not isinstance(methods, list) or any(
                not isinstance(method, str) or not method.strip() or
                method == ALL_METHODS_VALUE for method in methods):
            raise ValueError(f'Invalid {side} payment method catalog')
        validated[side] = list(dict.fromkeys(methods))
    return validated


def _load_all_method_catalogs(path: Path) -> dict:
    catalogs = _read_json(path, {})
    if not isinstance(catalogs, dict):
        raise ValueError('Payment method catalog must be an object')
    if set(catalogs).issubset(SIDES):
        return {}

    validated = {}
    for pair, catalog in catalogs.items():
        if not isinstance(pair, str) or not re.fullmatch(r'[A-Z0-9]{2,20}/[A-Z0-9]{2,20}', pair):
            raise ValueError('Payment method catalog contains an invalid pair')
        validated[pair] = _validate_pair_catalog(catalog)
    return validated


def load_method_catalog(
        path: Path = METHOD_CATALOG_PATH,
        asset: str = DEFAULT_ASSET,
        fiat: str = DEFAULT_FIAT) -> dict:
    catalogs = _load_all_method_catalogs(path)
    return catalogs.get(_pair_key(asset, fiat), {side: [] for side in SIDES})


def record_observed_methods(
        side: str,
        advertisements: list,
        path: Path = METHOD_CATALOG_PATH,
        asset: str = DEFAULT_ASSET,
        fiat: str = DEFAULT_FIAT) -> dict:
    if side not in SIDES:
        raise ValueError(f'Unsupported trade side: {side}')
    pair = _pair_key(asset, fiat)

    observed = []
    for row in advertisements:
        if not isinstance(row, dict):
            continue
        adv = row.get('adv')
        if not isinstance(adv, dict):
            continue
        trade_methods = adv.get('tradeMethods', [])
        if not isinstance(trade_methods, list):
            continue
        for method in trade_methods:
            if not isinstance(method, dict):
                continue
            identifier = method.get('identifier')
            if (isinstance(identifier, str) and identifier.strip() and
                    identifier != ALL_METHODS_VALUE):
                observed.append(identifier)

    if not observed:
        return load_method_catalog(path, asset, fiat)

    with _write_lock:
        catalogs = _load_all_method_catalogs(path)
        catalog = catalogs.get(pair, {item: [] for item in SIDES})
        catalog[side] = list(dict.fromkeys(catalog[side] + observed))
        catalogs[pair] = catalog
        _write_json_atomically(path, catalogs)
    return catalog


def load_filter_state(
        state_path: Path = FILTER_STATE_PATH,
        catalog_path: Path = METHOD_CATALOG_PATH,
        default_asset: str = DEFAULT_ASSET,
        default_fiat: str = DEFAULT_FIAT) -> dict:
    state = _read_json(
        state_path,
        {'asset': default_asset, 'fiat': default_fiat, **{side: None for side in SIDES}},
    )
    allowed_keys = {'asset', 'fiat', *SIDES}
    if not isinstance(state, dict) or set(state) - allowed_keys:
        raise ValueError('Runtime settings must contain only asset, fiat, buy, and sell')

    asset = validate_currency_code(state.get('asset', default_asset), 'Asset')
    fiat = validate_currency_code(state.get('fiat', default_fiat), 'Fiat')
    catalog = load_method_catalog(catalog_path, asset, fiat)
    validated = {'asset': asset, 'fiat': fiat}
    for side in SIDES:
        method = state.get(side)
        if method is not None and (not isinstance(method, str) or method not in catalog[side]):
            raise ValueError(f'Unknown {side} payment method selection')
        validated[side] = method
    return validated


def save_filter_state(
        selections: dict,
        state_path: Path = FILTER_STATE_PATH,
        catalog_path: Path = METHOD_CATALOG_PATH,
        default_asset: str = DEFAULT_ASSET,
        default_fiat: str = DEFAULT_FIAT) -> dict:
    allowed_keys = {'asset', 'fiat', *SIDES}
    if not isinstance(selections, dict) or set(selections) - allowed_keys or not set(SIDES).issubset(selections):
        raise ValueError('Runtime settings must specify buy and sell methods')

    asset = validate_currency_code(selections.get('asset', default_asset), 'Asset')
    fiat = validate_currency_code(selections.get('fiat', default_fiat), 'Fiat')
    pair = f'{asset}/{fiat}'
    catalog = load_method_catalog(catalog_path, asset, fiat)
    validated = {'asset': asset, 'fiat': fiat}
    for side in SIDES:
        method = selections[side]
        if method is not None and (not isinstance(method, str) or method not in catalog[side]):
            raise ValueError(f'Unknown {side} payment method selection for {pair}')
        validated[side] = method

    with _write_lock:
        _write_json_atomically(state_path, validated)
    return validated


def build_search_data(data: dict, selected_method: str | None, known_methods: list[str]) -> dict:
    if not isinstance(data, dict):
        raise ValueError('Binance search data must be an object')

    search_data = dict(data)
    search_data.pop('payTypes', None)
    if selected_method is None:
        return search_data
    if not isinstance(selected_method, str) or selected_method not in known_methods:
        raise ValueError('Selected payment method was not observed in returned advertisements')
    search_data['payTypes'] = [selected_method]
    return search_data


def dropdown_options(side: str, catalog: dict | None = None) -> list:
    if side not in SIDES:
        raise ValueError(f'Unsupported trade side: {side}')
    catalog = load_method_catalog() if catalog is None else catalog
    return (
        [{'label': 'All methods', 'value': ALL_METHODS_VALUE}] +
        [{'label': method, 'value': method} for method in catalog[side]]
    )
