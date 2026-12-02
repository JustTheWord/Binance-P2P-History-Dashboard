# Binance-P2P-Dashboard
Dashboard for exploring P2P trading history with exact configurations

![](images/dashboard.png)

## Installation

1. Clone the repo
```
$ git clone https://github.com/JustTheWord/Binance-P2P-History-Dashboard.git
```
2. Install pip
```
$ sudo apt install python3-pip
```
3. Install pipenv
```
$ pip install pipenv
```
4. Go to the repo
```
$ cd Binance-P2P-History-Dashboard
```
5. The client creates the `data/` and `logs/` directories automatically when it first runs.
6. Install from Pipfile all necessary packages
```
$ pipenv install
```
7. Thresholds and other collector settings can be changed in config.json.
```
$ vim config.json
```

The dashboard lets you change the asset/fiat pair and separate BUY/SELL payment methods at runtime. Click **Apply runtime settings**; the collector reads the saved settings on its next cycle, so pair and payment-method changes do not require editing config.json or restarting the apps. Data files include the pair in their names to keep different markets separate.

Payment-method options default to all methods and are learned only from `tradeMethods` on ads returned by Binance. There are no fabricated options or metadata endpoint calls; a pair with no returned ads will show only “All methods.”

 ![](images/config.png)
 ![](images/p2p_interface.png)

8. Activate the Pipenv shell
```
$ pipenv shell
```
9. Run client app in background
```
$ cd app ; [nohup] python3 run.py &
```
10. Run the dashboard server
```
$ cd ../dashboard ; python3 dashboard.py
```
