import warnings
warnings.filterwarnings("ignore")
import pandas as pd
import numpy as np
from requests import Session
import json
import pyotp
import hashlib
import time, datetime
import sys, os
import traceback
from execution.BrokerAccount import BrokerAccount
import execution.dns_patch  # noqa: F401  -- IPv4-only DNS patch (applied on import)
import execution.s3 as s3


BASE_URL = "https://openapi.motilaloswal.com/rest"
S3_BUCKET = "your-s3-bucket"
S3_CREDS_KEY = "Metadata/Credentials/{user_id}.json"
S3_REPORTS_PATH = "s3://your-s3-bucket/prod/common/customer/customer_accounts"

# Column layout of the Zerodha report files, Motilal data is mapped into the same layout
ZERODHA_HOLDING_COLS = ['tradingsymbol', 'exchange', 'instrument_token', 'isin', 'product', 'price', 'quantity',
                        'used_quantity', 't1_quantity', 'realised_quantity', 'authorised_quantity', 'authorised_date',
                        'authorisation', 'opening_quantity', 'short_quantity', 'collateral_quantity', 'las_quantity',
                        'collateral_type', 'discrepancy', 'average_price', 'last_price', 'close_price', 'pnl',
                        'day_change', 'day_change_percentage', 'mtf', 'cur_val', 'holding_percentage']
ZERODHA_POSITION_COLS = ['tradingsymbol', 'exchange', 'instrument_token', 'product', 'segment', 'quantity',
                         'overnight_quantity', 'overnight_price', 'overnight_value', 'multiplier', 'average_price',
                         'close_price', 'last_price', 'value', 'pnl', 'm2m', 'unrealised', 'realised', 'buy_quantity',
                         'buy_price', 'buy_value', 'buy_m2m', 'sell_quantity', 'sell_price', 'sell_value', 'sell_m2m',
                         'day_buy_quantity', 'day_buy_price', 'day_buy_value', 'day_sell_quantity', 'day_sell_price',
                         'day_sell_value', 'settlement']
ZERODHA_ORDER_COLS = ['account_id', 'placed_by', 'terminal_id', 'order_id', 'exchange_order_id', 'parent_order_id',
                      'status', 'status_message', 'status_message_raw', 'order_timestamp', 'exchange_update_timestamp',
                      'exchange_timestamp', 'variety', 'modified', 'exchange', 'tradingsymbol', 'instrument_token',
                      'order_type', 'transaction_type', 'validity', 'validity_ttl', 'product', 'quantity',
                      'disclosed_quantity', 'price', 'trigger_price', 'average_price', 'filled_quantity',
                      'pending_quantity', 'cancelled_quantity', 'market_protection', 'meta', 'meta_raw', 'tag', 'tags',
                      'guid']

# Margin summary row (srno) used as cash available for equity -- TODO verify against a real response
CASH_SRNO = 102


def _col(df, *names, default=np.nan):
    """Return the first column of df that exists among names (Motilal field names vary by API version)."""
    for n in names:
        if n in df.columns:
            return df[n]
    return pd.Series(default, index=df.index)


def _num(s):
    return pd.to_numeric(s, errors='coerce')


class Motilal(BrokerAccount):
    def __init__(self, config):
        super().__init__(config['name'])
        self.unique_id = config['name']
        self.user_id = config['user_id']
        self.client_id = config['user_id']
        self.user_pwd = config.get('user_pwd', '')
        self.api_key = config.get('api_key', '')
        self.api_secret = config.get('api_secret', '')
        self.totp_key = config.get('totp_key', '')
        self.dob = config.get('dob', '')  # DD/MM/YYYY, sent as "2FA" in login
        self.ip = config.get('ip', '127.0.0.1')
        self.mac = config.get('mac', '00:00:00:00:00:00')
        self.lots_to_trade = config.get('lots_to_trade', 1)
        self.broker = 'motilal'
        self.login_status = False
        self.auth_token = ''
        self.access_token = ''

        self.order_his = []
        self.order_his_info = {}
        self.order_id = None
        self.order_data = []
        self.inst_all_df = None
        self.api = Session()
        self.config_file_path = f'/home/tech/creds/{self.user_id}.json'
        self.prev_orders = pd.DataFrame()
        self.new_orders = pd.DataFrame(columns=ZERODHA_ORDER_COLS)
        self._holding = pd.DataFrame(columns=ZERODHA_HOLDING_COLS)
        self._positions = pd.DataFrame(columns=ZERODHA_POSITION_COLS)
        self.margins = None
        self.account_value = 0
        self.helper_api = False
        self._profile = None
        self._raw = {}  # last raw response per endpoint, for debugging the column mapping

    def __str__(self):
        return f"{self.unique_id}|{self.user_id}"

    def set_helper_api(self, api):
        self.helper_api = api

    # ------------------------------------------------------------------ http
    def _headers(self, source_id="DESKTOP"):
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "MOSL/V.1.1.0",
            "ApiKey": self.api_key,
            "apisecretkey": self.api_secret,
            "ClientLocalIp": self.ip,
            "ClientPublicIp": self.ip,
            "MacAddress": self.mac,
            "SourceId": source_id,
            "vendorinfo": self.user_id,
            "osname": "Linux",
            "osversion": "13",
            "devicemodel": "PC",
            "manufacturer": "Generic",
            "productname": "Python",
            "productversion": "1.0",
            "installedappid": "Python",
            "browsername": "Chrome",
            "browserversion": "1.0",
        }
        # TODO verify: docs say Authorization carries the login AuthToken; the access token goes in its own header
        if self.auth_token or self.access_token:
            headers["Authorization"] = self.auth_token or self.access_token
        if self.access_token:
            headers["accesstoken"] = self.access_token
        return headers

    @staticmethod
    def _parse(response):
        """MOFSL sometimes returns several JSON objects separated by new lines, take the first one."""
        try:
            return response.json()
        except ValueError:
            lines = [line.strip() for line in response.text.splitlines() if line.strip()]
            if not lines:
                return {'status': 'FAILED', 'message': 'Empty response', 'errorcode': ''}
            try:
                return json.loads(lines[0])
            except Exception:
                return {'status': 'FAILED', 'message': f'Could not parse response: {response.text[:200]}', 'errorcode': ''}

    def _post(self, path, payload=None, headers=None):
        url = f"{BASE_URL}/{path}"
        try:
            r = self.api.post(url, headers=headers or self._headers(), json=payload, timeout=30)
            res = self._parse(r)
        except Exception as e:
            res = {'status': 'FAILED', 'message': str(e), 'errorcode': ''}
        self._raw[path] = res
        return res

    @staticmethod
    def _ok(res):
        return isinstance(res, dict) and str(res.get('status', '')).upper() == 'SUCCESS'

    # ------------------------------------------------------------------ token storage
    def _read_local_creds(self):
        try:
            with open(self.config_file_path, 'r') as f:
                return json.load(f)
        except Exception as e:
            return {}

    def _read_s3_creds(self):
        try:
            res = s3.s3.get_object(Bucket=S3_BUCKET, Key=S3_CREDS_KEY.format(user_id=self.user_id))
            return json.loads(res['Body'].read().decode('utf-8'))
        except Exception as e:
            print(f'Error in getting token from s3 for {self.user_id}: {e}')
            return {}

    def get_access_token_from_config(self):
        return self._read_local_creds().get('access_token', '')

    def save_access_token(self):
        data = {'user_id': self.user_id, 'access_token': self.access_token, 'auth_token': self.auth_token}
        try:
            accounts_config = self._read_local_creds()
            accounts_config.update(data)
            with open(self.config_file_path, 'w') as f:
                json.dump(accounts_config, f)
        except Exception as e:
            print(f'Error in saving token locally for {self}: {e}')
        try:
            s3.s3.put_object(Bucket=S3_BUCKET, Key=S3_CREDS_KEY.format(user_id=self.user_id),
                             Body=json.dumps(data).encode('utf-8'), ContentType='application/json')
        except Exception as e:
            print(f'Error in saving token to s3 for {self}: {e}')
        return True

    def _use_creds(self, creds, source):
        access_token = creds.get('access_token', '')
        if not isinstance(access_token, str) or access_token == '':
            print(f'Access token not found in {source}.')
            return False
        self.access_token = access_token
        self.auth_token = creds.get('auth_token', '') or ''
        if self.check_login_status():
            print(f'Access Token taken from {source}')
            return True
        print(f'Invalid {source} access_token {access_token}')
        self.access_token = ''
        self.auth_token = ''
        return False

    # ------------------------------------------------------------------ login
    def generate_access_token(self):
        missing = [k for k, v in {'user_pwd': self.user_pwd, 'api_key': self.api_key, 'api_secret': self.api_secret,
                                   'totp_key': self.totp_key, 'dob': self.dob}.items() if not v]
        if missing:
            print(f'❌Missing config for {self}: {", ".join(missing)}')
            return False
        try:
            self.auth_token = ''
            self.access_token = ''
            hashed_password = hashlib.sha256((self.user_pwd + self.api_key).encode('utf-8')).hexdigest()
            payload = {
                "userid": self.user_id,
                "password": hashed_password,
                "2FA": self.dob,
                "totp": str(pyotp.TOTP(self.totp_key).now()),
            }
            data = self._post("login/v7/authdirectapi", payload, headers=self._headers("WEB"))
            if not self._ok(data) or not data.get('AuthToken'):
                print(f'❌Login failed for {self}: {data.get("message")} {data.get("errorcode")}')
                return False
            self.auth_token = data['AuthToken']

            access_data = self._post("login/v1/getaccesstoken", headers=self._headers("DESKTOP"))
            if not self._ok(access_data) or not access_data.get('accesstoken'):
                print(f'❌Access token failed for {self}: {access_data.get("message")} {access_data.get("errorcode")}')
                return False
            self.access_token = access_data['accesstoken']
            return True
        except Exception as e:
            print(f'❌Error in generating access token for {self}: {e}')
            return False

    def check_login_status(self):
        if not (self.auth_token or self.access_token):
            print('Token is not set, so returning false in login status')
            self.login_status = False
            return False
        res = self._post("login/v5/getprofile", {"clientcode": self.client_id})
        self.login_status = self._ok(res)
        if self.login_status:
            self._profile = res.get('data')
            print("✅ Logged in. User ID:", self.user_id)
        else:
            print("Not logged in or access token expired:", res.get('message'), res.get('errorcode'))
        return self.login_status

    def login(self):
        print('Logging in : ', self.unique_id, self.user_id, '*****', self.api_key, '*****')
        if self.login_status and self.check_login_status():
            return True
        if self._use_creds(self._read_local_creds(), 'archive'):
            return True
        if self._use_creds(self._read_s3_creds(), 's3'):
            return True
        print('Generating new access token...')
        if not self.generate_access_token():
            print('❌Logging failed', self)
            return False
        self.save_access_token()
        return self.check_login_status()

    def update_login_status(self):
        return self.check_login_status()

    # ------------------------------------------------------------------ instruments
    def get_token_universe(self, exchanges=None):
        if exchanges is None:
            exchanges = ['NSE', 'BSE', 'NSEFO', 'BSEFO', 'MCX']
        all_data = []
        for ex in exchanges:
            res = self._post("report/v3/getscripsbyexchangename", {"exchangename": ex})
            if self._ok(res) and res.get('data'):
                all_data.append(pd.DataFrame(res['data']))
            else:
                print(f'Error in getting instruments for {ex}: {res.get("message")}')
        if not all_data:
            raise Exception("Failed to download contract master")
        inst_all = pd.concat(all_data).reset_index(drop=True)
        inst_all['instrumentname'] = _col(inst_all, 'instrumentname', default='').fillna('').astype(str).str.strip()
        inst_all['instrumentname'] = inst_all['instrumentname'].replace('', 'EQ')
        # Zerodha style columns so the rest of the code can use the same names
        inst_all['tradingsymbol'] = _col(inst_all, 'scripshortname', 'scripname').astype(str).str.strip()
        inst_all['exchange'] = _col(inst_all, 'exchangename', 'exchange')
        inst_all['instrument_token'] = _col(inst_all, 'scripcode', 'symboltoken')
        inst_all['isin'] = _col(inst_all, 'scripisinno', 'isin')
        inst_all['instrument_type'] = inst_all['instrumentname']
        inst_all['lot_size'] = _num(_col(inst_all, 'marketlot', 'lotsize', default=1)).fillna(1)
        # TODO verify: tick size unit (rupees or paise) in the scrip master
        inst_all['tick_size'] = _num(_col(inst_all, 'ticksize', 'tick_size', default=0.05)).fillna(0.05)
        self.inst_all_df = inst_all
        print('Master data is set ', inst_all.shape)
        return True

    def set_inst_df(self, inst_all_df=None):
        # Zerodha instruments do not apply to Motilal, download Motilal's own scrip master
        try:
            return self.get_token_universe()
        except Exception as e:
            print(f'Error in set_inst_df: {e}')
            return False

    def search_symbol(self, sym, instrument_type=None):
        df_temp = self.inst_all_df
        if instrument_type:
            df_temp = df_temp[(df_temp['tradingsymbol'].str.lower().str.contains(sym.lower(), regex=False)) & (df_temp['instrument_type'] == instrument_type)]
        else:
            df_temp = df_temp[df_temp['tradingsymbol'].str.lower().str.contains(sym.lower(), regex=False)]
        return df_temp.copy()

    def get_sym_info(self, sym, instrument_type='EQ'):
        df_temp = self.search_symbol(sym, instrument_type)
        df_temp = df_temp[df_temp['exchange'].isin(['NSE', 'BSE', 'MCX', 'NSEFO', 'BSEFO'])]
        if not df_temp[df_temp['exchange'] == 'NSE'].empty:
            return df_temp[df_temp['exchange'] == 'NSE']
        return df_temp

    def _ltp_one(self, exchange, scripcode):
        res = self._post("report/v3/getltpdata", {"exchange": exchange, "scripcode": int(scripcode)})
        if not self._ok(res) or not res.get('data'):
            return None
        data = res['data']
        # LTP data is in paise
        return {'last_price': float(data.get('ltp', 0)) / 100,
                'close_price': float(data.get('close', 0)) / 100}

    def get_ltp(self, df_temp):
        """Same output as Zerodha: {'EXCHANGE:SYMBOL': {'last_price': x, 'close_price': y}}"""
        ltp_data = {}
        for _, row in df_temp.iterrows():
            try:
                data = self._ltp_one(row['exchange'], row['instrument_token'])
                if data:
                    ltp_data[f"{row['exchange']}:{row['tradingsymbol']}"] = data
            except Exception as e:
                print(f"Error in getting ltp for {row['tradingsymbol']}: {e}")
        return ltp_data

    # ------------------------------------------------------------------ orders
    def _send_order(self, sym_row, quantity, direction, order_type, price, tag_):
        exchange = sym_row['exchange']
        lot_size = int(sym_row.get('lot_size', 1) or 1)
        # Motilal takes quantity in lots, for equity the lot size is 1
        quantity_in_lot = int(quantity // lot_size) if exchange not in ['NSE', 'BSE'] else int(quantity)
        if quantity_in_lot == 0:
            return {'error': f'quantity {quantity} is less than lot size {lot_size}'}
        payload = {
            "exchange": exchange,
            "symboltoken": int(sym_row['instrument_token']),
            "buyorsell": "BUY" if direction == "BUY" else "SELL",
            "ordertype": order_type,
            "producttype": "DELIVERY" if exchange in ['NSE', 'BSE'] else "NORMAL",
            "orderduration": "DAY",
            "price": float(price),
            "triggerprice": 0,
            "quantityinlot": quantity_in_lot,
            "disclosedquantity": 0,
            "amoorder": "N",
            "tag": str(tag_)[:10],
        }
        res = self._post("trans/v2/placeorder", payload)
        if self._ok(res):
            return {'order': res.get('uniqueorderid'), 'error': np.nan}
        return {'error': f"{res.get('message')} {res.get('errorcode')}"}

    def place_mkt_trade(self, symbol, quantity, direction, amount_data, inst_type='EQ', tag_='algo'):
        if quantity == 0:
            return {'error': 'quantity is 0'}
        quantity = int(abs(quantity))
        try:
            sym_info = self.get_sym_info(symbol, inst_type)
            if sym_info.shape[0] > 1:
                sym_info = sym_info[sym_info['tradingsymbol'] == symbol].copy()

            ltp_data = {}
            ltp = -1
            if sym_info.shape[0] == 1:
                ltp_data = self.get_ltp(sym_info)
                selected_sym_data = sym_info.iloc[0].to_dict()
                exchange = selected_sym_data['exchange']
                stock_symbol = selected_sym_data['tradingsymbol']
                final_symbol = f'{exchange}:{stock_symbol}'
                ltp = ltp_data.get(final_symbol, {}).get("last_price", -1)
                print(f'SELECTED symbol is {final_symbol}, {ltp=}')
            else:
                ltp_data = self.get_ltp(sym_info)
                print(f'multiple symbols were found , PLease select one {sym_info.to_dict()}, {ltp_data=}')
                return -1
            cash_available = self.get_cash_for_eq()
            print(f"{direction} Order : {symbol}, Qty : {quantity}, LTP: {ltp}, Value: {ltp*quantity}, {cash_available=}")
            ## Get avaialble cash
            if (direction == "BUY") and (cash_available < (ltp * quantity)) and (amount_data.get('inst_type', 'EQ') == 'EQ'):
                reduced_qty = int(max(0, cash_available) // ltp)
                print(f'Reducing the buy quantity as cash is not sufficient, {cash_available=}, {reduced_qty=} :)')
                quantity = reduced_qty
                if quantity == 0:
                    return {'error': 'quantity is 0'}
            price_limit = ltp * (1 + ((1 if direction == "BUY" else -1) * 0.01))
            tick_size = float(selected_sym_data['tick_size'])
            price_limit = int(((price_limit * 100) // (tick_size * 100)) * (tick_size * 100)) / 100
            print(f'Sending order now in {symbol=} {quantity}')
            if exchange in ['MCX']:
                return self._send_order(selected_sym_data, quantity, direction, "LIMIT", price_limit, tag_)
            return self._send_order(selected_sym_data, quantity, direction, "MARKET", 0, tag_)
        except Exception as e:
            print(traceback.print_exc())
            return {'error': f"{e}"}

    def place_limit_trade(self, symbol, quantity, direction, amount_data, limit_price, inst_type='EQ', tag_='algo'):
        if quantity == 0:
            return {'error': 'quantity is 0'}
        quantity = int(abs(quantity))
        try:
            sym_info = self.get_sym_info(symbol, inst_type)
            if sym_info.shape[0] > 1:
                sym_info = sym_info[sym_info['tradingsymbol'] == symbol].copy()

            if sym_info.shape[0] == 0:
                return {'error': f'Symbol not found: {symbol}'}

            selected_sym_data = sym_info.iloc[0].to_dict()
            exchange = selected_sym_data['exchange']

            # Round limit_price to tick size
            tick_size = float(selected_sym_data['tick_size'])
            price_limit = int(((limit_price * 100) // (tick_size * 100)) * (tick_size * 100)) / 100

            log_msg = f'LIMIT Order: {symbol}, Qty: {quantity}, Direction: {direction}, Limit Price: {price_limit}, Exchange: {exchange}'
            if hasattr(self, 'logger') and self.logger:
                self.logger.log_system(event='motilal_limit_order_placing', message=log_msg, symbol=symbol,
                                       quantity=quantity, direction=direction, limit_price=price_limit, exchange=exchange)
            else:
                print(log_msg)

            if (direction == "BUY") and (amount_data.get('inst_type', 'EQ') == 'EQ'):
                cash_available = self.get_cash_for_eq()
                if cash_available < (price_limit * quantity):
                    reduced_qty = int(max(0, cash_available) // price_limit)
                    log_msg = f'Reducing the buy quantity as cash is not sufficient, {cash_available=}, {reduced_qty=}'
                    if hasattr(self, 'logger') and self.logger:
                        self.logger.log_warning(event='motilal_cash_insufficient', message=log_msg, symbol=symbol,
                                                cash_available=cash_available, reduced_qty=reduced_qty,
                                                limit_price=price_limit, quantity=quantity)
                    else:
                        print(log_msg)
                    quantity = reduced_qty
                    if quantity == 0:
                        return {'error': 'quantity is 0 after cash check'}

            return self._send_order(selected_sym_data, quantity, direction, "LIMIT", price_limit, tag_)
        except Exception as e:
            return {'error': f"{e}"}

    def place_order(self, ins_data, quantity, order_type, amount_data, tag_='Aryan2'):
        if (quantity == 0) and (amount_data.get('percentage', 0) != 0):
            self.get_portfolio(False)
            holdings = self._holding
            sym = ins_data['symbol']
            quantity_dict_all = holdings.set_index('tradingsymbol')['quantity']
            coll_quantity_dict_all = holdings.set_index('tradingsymbol')['collateral_quantity']
            total_qty_sym = quantity_dict_all.get(sym, 0) + coll_quantity_dict_all.get(sym, 0)
            print(f'{total_qty_sym=}, {quantity_dict_all.get(sym, 0)=}, {coll_quantity_dict_all.get(sym, 0)}')
            qty_to_trade = int(total_qty_sym * amount_data['percentage'] / 100)
            amount_data['qty'] = qty_to_trade
            quantity = qty_to_trade

        order_data = self.place_mkt_trade(ins_data['symbol'], quantity, order_type, amount_data, ins_data['inst_type'], tag_)
        self.order_data.append(order_data)
        if not isinstance(order_data, dict):
            return {'error': f'Order not placed: {order_data}'}
        if not pd.isna(order_data.get('error', np.nan)):
            print('❌Error in placing order: ', order_data['error'])
        else:
            try:
                self.order_id = order_data['order']
                self.order_his_info[self.order_id] = {'symbol': ins_data['symbol'], 'q': quantity, 'order_type': order_type}
            except Exception as e:
                print('Error in getting the order_id but order was sent.', e, order_data)
        return order_data

    @staticmethod
    def _std_status(raw_status, filled_qty, pending_qty):
        raw_status = str(raw_status).upper()
        if 'REJECT' in raw_status or 'ERROR' in raw_status:
            return 'REJECTED'
        if 'CANCEL' in raw_status:
            return 'CANCELLED'
        if filled_qty > 0 and pending_qty > 0:
            return 'PARTIALLY_FILLED'
        if 'TRADED' in raw_status or 'COMPLETE' in raw_status or (filled_qty > 0 and pending_qty == 0):
            return 'COMPLETE'
        return 'OPEN'

    def check_order_status(self, order_id) -> dict:
        """Return standardised order status dict, same as Zerodha."""
        try:
            res = self._post("book/v5/getorderdetailbyuniqueorderid", {"uniqueorderid": str(order_id)})
            if not self._ok(res) or not res.get('data'):
                raise Exception(f"{res.get('message')} {res.get('errorcode')}")
            data = res['data']
            latest = data[-1] if isinstance(data, list) else data

            filled_qty = float(latest.get('qtytradedtoday', 0) or 0)
            total_qty = float(latest.get('orderqty', 0) or 0)
            pending_qty = float(latest.get('totalqtyremaining', max(0.0, total_qty - filled_qty)) or 0)
            avg_price = float(latest.get('averageprice', 0) or 0)
            raw_status = latest.get('orderstatus', 'UNKNOWN')

            return {
                'status': self._std_status(raw_status, filled_qty, pending_qty),
                'filled_qty': filled_qty,
                'pending_qty': pending_qty,
                'average_price': avg_price,
                'order_id': str(order_id),
            }
        except Exception as e:
            return {
                'status': 'UNKNOWN',
                'filled_qty': 0,
                'pending_qty': 0,
                'average_price': 0,
                'order_id': str(order_id),
                'error': str(e),
            }

    def cancel_order(self, order_id) -> dict:
        """Cancel an open order on Motilal."""
        res = self._post("trans/v2/cancelorder", {"uniqueorderid": str(order_id)})
        if self._ok(res):
            return {'success': True, 'error': None}
        return {'success': False, 'error': f"{res.get('message')} {res.get('errorcode')}"}

    def get_orders(self):
        res = self._post("book/v5/getorderbook", {"clientcode": self.client_id})
        if not self._ok(res):
            # No orders today also comes back as a failure with a message
            print(f"Order book: {res.get('message')} {res.get('errorcode')}")
        raw = pd.DataFrame(res.get('data') or [])
        new_orders = self._map_orders(raw)
        self.prev_orders = self.new_orders
        self.new_orders = new_orders
        return new_orders

    def _map_orders(self, raw):
        df = pd.DataFrame(index=raw.index, columns=ZERODHA_ORDER_COLS)
        if raw.empty:
            return df
        filled = _num(_col(raw, 'qtytradedtoday', 'tradedquantity')).fillna(0)
        total = _num(_col(raw, 'orderqty', 'quantity')).fillna(0)
        pending = _num(_col(raw, 'totalqtyremaining')).fillna(total - filled)
        df['account_id'] = self.user_id
        df['placed_by'] = self.user_id
        df['order_id'] = _col(raw, 'uniqueorderid')
        df['exchange_order_id'] = _col(raw, 'exchorderid', 'exchangeorderid')
        df['status'] = [self._std_status(s, f, p) for s, f, p in zip(_col(raw, 'orderstatus', default=''), filled, pending)]
        df['status_message'] = _col(raw, 'error', 'rejectionreason')
        df['status_message_raw'] = _col(raw, 'orderstatus')
        df['order_timestamp'] = _col(raw, 'recordinserttime', 'orderdate')
        df['exchange_update_timestamp'] = _col(raw, 'lastmodifiedtime')
        df['exchange_timestamp'] = _col(raw, 'exchangetime', 'lastmodifiedtime')
        df['variety'] = np.where(_col(raw, 'amoorder', default='N').astype(str).str.upper() == 'Y', 'amo', 'regular')
        df['exchange'] = _col(raw, 'exchange')
        df['tradingsymbol'] = _col(raw, 'symbol')
        df['instrument_token'] = _col(raw, 'symboltoken')
        df['order_type'] = _col(raw, 'ordertype')
        df['transaction_type'] = _col(raw, 'buyorsell')
        df['validity'] = _col(raw, 'orderduration')
        df['product'] = _col(raw, 'producttype')
        df['quantity'] = total
        df['disclosed_quantity'] = _col(raw, 'disclosedquantity')
        df['price'] = _col(raw, 'price')
        df['trigger_price'] = _col(raw, 'triggerprice')
        df['average_price'] = _col(raw, 'averageprice')
        df['filled_quantity'] = filled
        df['pending_quantity'] = pending
        df['cancelled_quantity'] = np.where(df['status'] == 'CANCELLED', pending, 0)
        df['tag'] = _col(raw, 'tag')
        return df

    # ------------------------------------------------------------------ funds
    def get_cash_and_margin(self):
        """
        Returns a dict like Zerodha: {'available': {...}, 'utilised': {...}, 'net': x}
        self.margins keeps the raw Motilal margin summary.
        """
        try:
            res = self._post("report/v3/getreportmarginsummary", {"clientcode": self.client_id})
            if not self._ok(res):
                raise Exception(f"{res.get('message')} {res.get('errorcode')}")
            margins = pd.DataFrame(res.get('data') or [])
            self.margins = margins
            amount = _num(_col(margins, 'amount')).fillna(0)
            available = dict(zip(_col(margins, 'particulars').astype(str).str.strip(), amount))
            cash_row = amount[_num(_col(margins, 'srno')) == CASH_SRNO]
            live_balance = float(cash_row.iloc[0]) if not cash_row.empty else 0.0
            available['live_balance'] = live_balance
            return {
                'available': available,
                'utilised': {},
                'net': live_balance,
            }
        except Exception as e:
            print("Error fetching margin:", e)
            return None

    def get_cash_for_eq(self):
        data = self.get_cash_and_margin()
        return data['available']['live_balance'] if data else 0.0

    # ------------------------------------------------------------------ portfolio
    def get_holdings(self):
        """
        Fetch and return current holdings as a list of dicts with Zerodha columns.
        """
        try:
            res = self._post("report/v3/getdpholding", {"clientcode": self.client_id})
            if not self._ok(res):
                print(f"Holdings: {res.get('message')} {res.get('errorcode')}")
                return []
            return self._map_holdings(pd.DataFrame(res.get('data') or [])).to_dict('records')
        except Exception as e:
            print("Error fetching holdings:", e)
            return []

    def _map_holdings(self, raw):
        df = pd.DataFrame(index=raw.index, columns=ZERODHA_HOLDING_COLS)
        if raw.empty:
            return df
        nse_token = _num(_col(raw, 'nsesymboltoken'))
        bse_token = _num(_col(raw, 'bsesymboltoken'))
        use_nse = nse_token.fillna(0) > 0
        qty = _num(_col(raw, 'dpquantity')).fillna(0)
        isin = _col(raw, 'scripisinno')
        symbol = _col(raw, 'scripname').astype(str).str.strip()
        # Prefer the NSE trading symbol from the scrip master, holdings only have the scrip name
        if self.inst_all_df is not None:
            eq = self.inst_all_df[(self.inst_all_df['instrument_type'] == 'EQ') & self.inst_all_df['exchange'].isin(['NSE', 'BSE'])]
            eq = eq.sort_values('exchange', key=lambda s: s != 'NSE').drop_duplicates('isin')
            symbol = isin.map(eq.set_index('isin')['tradingsymbol']).fillna(symbol)
        df['tradingsymbol'] = symbol
        df['exchange'] = np.where(use_nse, 'NSE', 'BSE')
        df['instrument_token'] = np.where(use_nse, nse_token, bse_token)
        df['isin'] = isin
        df['product'] = 'CNC'
        df['price'] = 0
        df['quantity'] = qty
        df['used_quantity'] = _num(_col(raw, 'blockedquantity')).fillna(0)
        df['t1_quantity'] = 0
        df['realised_quantity'] = qty
        df['opening_quantity'] = qty
        df['short_quantity'] = 0
        df['collateral_quantity'] = _num(_col(raw, 'collateralquantity', default=0)).fillna(0)
        df['las_quantity'] = 0
        df['discrepancy'] = False
        df['average_price'] = _num(_col(raw, 'buyavgprice')).fillna(0)
        return df

    def _add_holding_prices(self, df):
        last_prices, close_prices = [], []
        for _, row in df.iterrows():
            data = None
            try:
                if pd.notna(row['instrument_token']) and row['instrument_token'] > 0:
                    data = self._ltp_one(row['exchange'], row['instrument_token'])
            except Exception as e:
                print(f"Error in getting ltp for {row['tradingsymbol']}: {e}")
            last_prices.append(data['last_price'] if data else np.nan)
            close_prices.append(data['close_price'] if data else np.nan)
        df['last_price'] = last_prices
        df['close_price'] = close_prices
        total_qty = df['quantity'] + df['collateral_quantity']
        df['pnl'] = (df['last_price'] - df['average_price']) * total_qty
        df['day_change'] = df['last_price'] - df['close_price']
        df['day_change_percentage'] = (df['day_change'] / df['close_price'].replace(0, np.nan)) * 100
        df['cur_val'] = df['last_price'] * total_qty
        return df

    def get_positions(self):
        """
        Fetch and return today's positions as a list of dicts with Zerodha columns.
        """
        try:
            res = self._post("book/v4/getposition", {"clientcode": self.client_id})
            if not self._ok(res):
                print(f"Positions: {res.get('message')} {res.get('errorcode')}")
                return []
            return self._map_positions(pd.DataFrame(res.get('data') or [])).to_dict('records')
        except Exception as e:
            print("Error fetching positions:", e)
            return []

    def _map_positions(self, raw):
        df = pd.DataFrame(index=raw.index, columns=ZERODHA_POSITION_COLS)
        if raw.empty:
            return df
        buy_qty = _num(_col(raw, 'buyquantity')).fillna(0)
        sell_qty = _num(_col(raw, 'sellquantity')).fillna(0)
        buy_value = _num(_col(raw, 'buyamount')).fillna(0)
        sell_value = _num(_col(raw, 'sellamount')).fillna(0)
        multiplier = _num(_col(raw, 'multiplier', default=1)).fillna(1)
        last_price = _num(_col(raw, 'LTP', 'ltp'))
        quantity = buy_qty - sell_qty
        df['tradingsymbol'] = _col(raw, 'symbol')
        df['exchange'] = _col(raw, 'exchange')
        df['instrument_token'] = _col(raw, 'symboltoken')
        df['product'] = _col(raw, 'productname')
        df['quantity'] = quantity
        df['multiplier'] = multiplier
        df['buy_quantity'] = buy_qty
        df['sell_quantity'] = sell_qty
        df['buy_value'] = buy_value
        df['sell_value'] = sell_value
        df['buy_price'] = (buy_value / buy_qty.replace(0, np.nan)).fillna(0)
        df['sell_price'] = (sell_value / sell_qty.replace(0, np.nan)).fillna(0)
        df['average_price'] = np.where(quantity >= 0, df['buy_price'], df['sell_price'])
        df['last_price'] = last_price
        df['value'] = sell_value - buy_value
        df['pnl'] = (sell_value - buy_value) + (quantity * last_price.fillna(0) * multiplier)
        df['m2m'] = _num(_col(raw, 'marktomarket')).fillna(df['pnl'])
        df['settlement'] = False
        return df

    def get_portfolio(self, display_=True):
        print(' ------------------- ', self, '------------------------')
        if self.inst_all_df is None:
            try:
                self.get_token_universe(['NSE', 'BSE'])
            except Exception as e:
                print(f'Error in getting scrip master, using scrip names: {e}')
        holdings = self.get_holdings()
        cash = self.get_cash_and_margin()
        live_balance = cash['available']['live_balance'] if cash else 0.0
        print('Live Balance is: ', live_balance)

        positions = self.get_positions()
        df_positions = pd.DataFrame(positions, columns=ZERODHA_POSITION_COLS)
        self._positions = df_positions

        acc_value = live_balance + _num(df_positions['m2m']).fillna(0).sum()
        if holdings:
            df_holdings = pd.DataFrame(holdings, columns=ZERODHA_HOLDING_COLS)
            df_holdings = df_holdings[(df_holdings['quantity'] + df_holdings['collateral_quantity']) != 0]
            df_holdings = self._add_holding_prices(df_holdings)
            acc_value += df_holdings['cur_val'].fillna(0).sum()
            df_holdings['holding_percentage'] = (df_holdings['cur_val'] / acc_value) * 100 if acc_value else np.nan
            self._holding = df_holdings.sort_values('holding_percentage', ascending=False)
        else:
            self._holding = pd.DataFrame(columns=ZERODHA_HOLDING_COLS)
        self.account_value = acc_value

        if display_:
            print("📊 Holdings:")
            print(self._holding[["tradingsymbol", "quantity", 'collateral_quantity', "average_price", "last_price", 'pnl',
                                 'day_change_percentage', 'cur_val', 'holding_percentage']])
            print("\n📈 Positions:")
            print(df_positions[["tradingsymbol", "quantity", "average_price", "last_price", "pnl"]])

    # ------------------------------------------------------------------ reports
    def save_reports(self, base_path=S3_REPORTS_PATH):
        """Write the same 5 report files the report script writes for Zerodha."""
        today = str(datetime.datetime.today())[:10].replace("-", "")
        if not base_path.startswith('s3://'):
            for folder in ['positions', 'holding', 'orders', 'balance']:
                os.makedirs(f"{base_path}/customer_accounts_{folder}", exist_ok=True)
        self._positions.to_csv(f"{base_path}/customer_accounts_positions/{self}_positions_{today}")
        self._holding.to_csv(f"{base_path}/customer_accounts_holding/{self}_holding_{today}")
        self.new_orders.to_csv(f"{base_path}/customer_accounts_orders/{self}_orders_{today}")
        pd.DataFrame(self.get_cash_and_margin()).to_csv(f"{base_path}/customer_accounts_balance/{self}_balance_{today}")
        pd.DataFrame(self.margins).to_csv(f"{base_path}/customer_accounts_balance/{self}_raw_margin_{today}")
        return True

    def dump_raw(self, out_dir):
        """Save the last raw response of every endpoint, used to check the column mapping."""
        os.makedirs(out_dir, exist_ok=True)
        for path, res in self._raw.items():
            with open(os.path.join(out_dir, path.replace('/', '_') + '.json'), 'w') as f:
                json.dump(res, f, indent=2, default=str)


if __name__ == "__main__":
    # Test run, writes nothing to S3 reports:
    #   python -m execution.Motilal_SS /path/to/motilal_account.json [out_dir]
    with open(sys.argv[1], 'r') as f:
        account = json.load(f)
    out_dir = sys.argv[2] if len(sys.argv) > 2 else './motilal_test'
    mo = Motilal(account)
    if mo.login():
        mo.get_portfolio()
        mo.get_orders()
        mo.save_reports(base_path=out_dir)
    mo.dump_raw(os.path.join(out_dir, 'raw'))
