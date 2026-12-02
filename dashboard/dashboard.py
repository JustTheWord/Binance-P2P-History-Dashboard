import os
import sys
from datetime import datetime as dt
from pathlib import Path
from dash import Dash, html, dcc, Input, Output, State, no_update
import dash_bootstrap_components as dbc
import plotly.express as px
import pandas as pd
import json

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / 'app'))
from payment_filters import (  # noqa: E402
    ALL_METHODS_VALUE,
    dropdown_options,
    load_filter_state,
    load_method_catalog,
    save_filter_state,
    validate_currency_code,
)

CONFIG = json.loads((PROJECT_ROOT / 'config.json').read_text(encoding='utf-8'))
DEFAULT_ASSET = CONFIG['buy']['data']['asset']
DEFAULT_FIAT = CONFIG['buy']['data']['fiat']
INITIAL_FILTERS = load_filter_state(default_asset=DEFAULT_ASSET, default_fiat=DEFAULT_FIAT)
trade_method = 'buy'  # for interactive toggle button


app = Dash(__name__, external_stylesheets=[dbc.themes.BOOTSTRAP])

main = html.Div(className='main', children=[

    html.Div(className='info-container', children=[

        html.Div(className='interface-container', children=[

            html.Div(className='trade-method-container', children=[
                dbc.Button("BUY", id='buy-toggle', color="white", className="mr-1",  n_clicks=0, value='on'),
                dbc.Button("SELL", id='sell-toggle', color="white", className="mr-1",  n_clicks=0, value='off')
            ]),

            html.Div(className='count-method', children=[
                dbc.Button("TOP", id='top-toggle', color="white", className="mr-1",  n_clicks=0, value='off'),
                dbc.Button("AVERAGE", id='average-toggle', color="white", className="mr-1",  n_clicks=0, value='on')
            ]),

            html.Div(className='date-container', children=[

                html.H1('Choose date:'),

                dcc.DatePickerSingle(
                    id='my-date-picker-single',
                    min_date_allowed=dt(2022, 12, 23),
                    max_date_allowed=dt(2030, 1, 1),
                    date=dt.date(dt.now()),
                    display_format='DD.MM.YYYY',
                ),
            ]),
            html.Div(className='payment-method-container', children=[
                html.Label('Asset', htmlFor='runtime-asset'),
                dcc.Input(
                    id='runtime-asset',
                    type='text',
                    value=INITIAL_FILTERS['asset'],
                    maxLength=20,
                    debounce=True,
                ),
                html.Label('Fiat', htmlFor='runtime-fiat'),
                dcc.Input(
                    id='runtime-fiat',
                    type='text',
                    value=INITIAL_FILTERS['fiat'],
                    maxLength=20,
                    debounce=True,
                ),
                html.Label('BUY payment method', htmlFor='buy-payment-method'),
                dcc.Dropdown(
                    id='buy-payment-method',
                    options=dropdown_options(
                        'buy',
                        load_method_catalog(asset=INITIAL_FILTERS['asset'], fiat=INITIAL_FILTERS['fiat']),
                    ),
                    value=INITIAL_FILTERS['buy'] or ALL_METHODS_VALUE,
                    clearable=False,
                    searchable=True,
                ),
                html.Label('SELL payment method', htmlFor='sell-payment-method'),
                dcc.Dropdown(
                    id='sell-payment-method',
                    options=dropdown_options(
                        'sell',
                        load_method_catalog(asset=INITIAL_FILTERS['asset'], fiat=INITIAL_FILTERS['fiat']),
                    ),
                    value=INITIAL_FILTERS['sell'] or ALL_METHODS_VALUE,
                    clearable=False,
                    searchable=True,
                ),
                dbc.Button('Apply runtime settings', id='apply-runtime-settings', n_clicks=0),
                html.Div(id='runtime-settings-status'),
                html.Div(id='payment-method-info'),
                dcc.Interval(id='payment-method-refresh', interval=5000, n_intervals=0),
            ]),
        ]),
        dcc.Graph(id='line_chart', figure={})

    ]),
    dcc.Store(id='runtime-settings-store', data=INITIAL_FILTERS),
    html.Div(className='configuration-container', children=[
        html.H1('Configuration:'),

        html.Div(className='config-info-container', children=[

            html.Div(className='config-info', children=[
                html.H2(id='asset'),
                html.H2(id='fiat'),
            ]),

            html.Div(className='config-info', children=[
                html.H2(id='tradeMethods'),
                html.H2(id='finishRate'),
            ]),

            html.Div(className='config-info', children=[
                html.H2(id='orderCount'),
                html.H2(id='surplusAmount'),
            ]),

            html.Div(className='config-info', children=[
                html.H2(id='minSingleTransAmount'),
            ]),
        ])
    ])
])

# *********************************************************************************************************
app.layout = main
# *********************************************************************************************************


@app.callback(
    [Output('buy-payment-method', 'options'),
     Output('sell-payment-method', 'options'),
     Output('payment-method-info', 'children')],
    [Input('payment-method-refresh', 'n_intervals'),
     Input('runtime-asset', 'value'),
     Input('runtime-fiat', 'value')]
)
def refresh_payment_method_options(_n_intervals, asset, fiat):
    try:
        asset = validate_currency_code(asset, 'Asset')
        fiat = validate_currency_code(fiat, 'Fiat')
        catalog = load_method_catalog(asset=asset, fiat=fiat)
    except ValueError as exc:
        all_methods = [{'label': 'All methods', 'value': ALL_METHODS_VALUE}]
        return all_methods, all_methods, f'Enter a valid pair to load methods: {exc}'

    options = [dropdown_options(side, catalog) for side in ('buy', 'sell')]
    method_count = sum(len(catalog[side]) for side in ('buy', 'sell'))
    if method_count == 0:
        info = (
            f"No payment methods have been observed in returned {asset}/{fiat} ads yet. "
            "Options are learned from returned ads; no Binance metadata list is used."
        )
    else:
        info = f"Loaded {method_count} payment method option(s) observed in {asset}/{fiat} ads."
    return options[0], options[1], info


@app.callback(
    [Output('runtime-settings-status', 'children'),
     Output('runtime-settings-store', 'data'),
     Output('runtime-asset', 'value'),
     Output('runtime-fiat', 'value'),
     Output('buy-payment-method', 'value'),
     Output('sell-payment-method', 'value')],
    [Input('apply-runtime-settings', 'n_clicks')],
    [State('runtime-asset', 'value'),
     State('runtime-fiat', 'value'),
     State('buy-payment-method', 'value'),
     State('sell-payment-method', 'value'),
     State('runtime-settings-store', 'data')],
    prevent_initial_call=True,
)
def save_runtime_settings(_n_clicks, asset, fiat, buy_value, sell_value, current_settings):
    try:
        asset = validate_currency_code(asset, 'Asset')
        fiat = validate_currency_code(fiat, 'Fiat')
        catalog = load_method_catalog(asset=asset, fiat=fiat)
        pair_changed = (asset, fiat) != (
            current_settings.get('asset', DEFAULT_ASSET),
            current_settings.get('fiat', DEFAULT_FIAT),
        )
        selections = {
            'asset': asset,
            'fiat': fiat,
            'buy': None if buy_value == ALL_METHODS_VALUE else buy_value,
            'sell': None if sell_value == ALL_METHODS_VALUE else sell_value,
        }
        cleared_methods = []
        if pair_changed:
            for side in ('buy', 'sell'):
                selected = selections[side]
                if selected is not None and selected not in catalog[side]:
                    selections[side] = None
                    cleared_methods.append(side.upper())

        settings = save_filter_state(
            selections,
            default_asset=DEFAULT_ASSET,
            default_fiat=DEFAULT_FIAT,
        )
    except (OSError, ValueError) as exc:
        return f'Runtime settings were not saved: {exc}', no_update, no_update, no_update, no_update, no_update

    status = 'Runtime settings saved; the collector applies them on its next cycle.'
    if cleared_methods:
        status += f" {', '.join(cleared_methods)} method selection(s) were reset to All for the new pair."
    return (
        status,
        settings,
        settings['asset'],
        settings['fiat'],
        settings['buy'] or ALL_METHODS_VALUE,
        settings['sell'] or ALL_METHODS_VALUE,
    )


@app.callback(
    [Output('buy-toggle', 'style'),
     Output('sell-toggle', 'style'),
     Output('buy-toggle', 'value'),
     Output('sell-toggle', 'value'),
     Output('buy-toggle', 'n_clicks'),
     Output('sell-toggle', 'n_clicks')],

    [Input('buy-toggle', 'n_clicks'),
     Input('sell-toggle', 'n_clicks')],
)
def on_click(buy_click, sell_click):
    if buy_click < sell_click:
        return [{'backgroundColor': 'white', 'color': 'black'}, {'backgroundColor': '#007bff', 'color': 'white'},
                'off', 'on', 0, 0]
    else:
        return [{'backgroundColor': '#007bff', 'color': 'white'}, {'backgroundColor': 'white', 'color': 'black'},
                'on', 'off', 0, 0]



@app.callback(
    [Output('top-toggle', 'style'),
     Output('average-toggle', 'style'),
     Output('top-toggle', 'value'),
     Output('average-toggle', 'value'),
     Output('top-toggle', 'n_clicks'),
     Output('average-toggle', 'n_clicks')],

    [Input('top-toggle', 'n_clicks'),
     Input('average-toggle', 'n_clicks')],
)
def on_click(top_click, average_click):
    if top_click > average_click:
        return [{'backgroundColor': '#007bff', 'color': 'white'}, {'backgroundColor': 'white', 'color': 'black'},
                'on', 'off', 0, 0]
    else:
        return [{'backgroundColor': 'white', 'color': 'black'}, {'backgroundColor': '#007bff', 'color': 'white'},
                'off', 'on', 0, 0]



@app.callback(
    Output('line_chart', 'figure'),
    [Input('my-date-picker-single', 'date'),
        Input('buy-toggle', 'value'),
        Input('sell-toggle', 'value'),
        Input('top-toggle', 'value'),
        Input('average-toggle', 'value'),
        Input('runtime-settings-store', 'data')]
)
def update_dashboard(
        date,
        buy_toggle,
        sell_toggle,
        top_toggle,
        average_toggle,
        runtime_settings,
):
    global trade_method
    count_method = 'averagePrice'

    if buy_toggle == 'on':
        trade_method = 'buy'
    elif sell_toggle == 'on':
        trade_method = 'sell'

    if top_toggle == 'on':
        count_method = 'topPrice'
    elif average_toggle == 'on':
        count_method = 'averagePrice'

    year, month, day = date.split('-')
    date = f'{day}.{month}.{year[2:]}'

    asset = runtime_settings['asset']
    fiat = runtime_settings['fiat']

    title = f"P2P {asset}-{fiat} {date}"
    csv_path = PROJECT_ROOT / 'data' / f'{date}_{trade_method}_{asset}_{fiat}.csv'
    if not os.path.isfile(csv_path):
        fig = px.line(title=title)
        fig.add_annotation(
            text="No data available for this date.",
            x=0.5,
            y=0.5,
            xref='paper',
            yref='paper',
            showarrow=False,
        )
        return fig

    df = pd.read_csv(csv_path, sep=';')
    fig = px.line(x=df['date'], y=df[count_method],
                  labels={'x': 'Date', 'y': 'Price'},
                  title=title,
                  markers=True)

    return fig


@app.callback(
    [Output('asset', 'children'),
     Output('fiat', 'children'),
     Output('tradeMethods', 'children'),
     Output('finishRate', 'children'),
     Output('orderCount', 'children'),
     Output('surplusAmount', 'children'),
     Output('minSingleTransAmount', 'children')],
    [Input('buy-toggle', 'value'),
     Input('sell-toggle', 'value'),
     Input('runtime-settings-store', 'data')]
)
def update_config(buy_toggle, sell_toggle, runtime_settings):
    global trade_method

    if buy_toggle == 'on':
        trade_method = 'buy'
    elif sell_toggle == 'on':
        trade_method = 'sell'

    asset = runtime_settings['asset']
    fiat = runtime_settings['fiat']
    selected_method = runtime_settings[trade_method]
    trade_methods = 'All methods' if selected_method is None else selected_method
    finish_rate = CONFIG[trade_method]['monthFinishRate']
    order_count = CONFIG[trade_method]['monthOrderCount']
    surplus_amount = CONFIG[trade_method]['surplusAmount']

    return f"Asset: {asset}", f"Fiat: {fiat}", f"Trading methods: {trade_methods}", \
        f"Advertiser monthly finish rate: {finish_rate}", f"Minimum advertiser's monthly order count: {order_count}", \
        f"Minimum available amount of an advertisement: {surplus_amount} {asset}", \
        f"Maximum high limit of an advertisement: {CONFIG[trade_method]['minSingleTransAmount']} {fiat}"


if __name__ == "__main__":
    app.run_server(port=8000, debug=True)
