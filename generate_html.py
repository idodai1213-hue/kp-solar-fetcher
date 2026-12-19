import pandas as pd
import json
import os
import math

# ---------------------------------------------------------
# 単価・基本料金設定 (中部電力 eライフプラン)
# ---------------------------------------------------------
BASIC_CHARGE_PER_MONTH = 2551.40  # 基本料金 [円/月]
SELL_PRICE_PER_KWH = 16.0          # 売電単価 [円/kWh]

# eライフプラン 買電単価 [円/kWh]
PRICE_DAYTIME = 32.19     # デイタイム
PRICE_HOMETIME = 24.13    # @ホームタイム
PRICE_NIGHTTIME = 14.24   # ナイトタイム

LATITUDE = 35.333   # 多治見市の緯度
LONGITUDE = 137.033 # 多治見市の経度

PANEL_TILT_DEG = 25.0       # 屋根の傾斜角 [度]
PANEL_AZIMUTH_DEG = 142.0   # パネルの方位角 [度] (10:30ピーク)

# ---------------------------------------------------------
# 地形（山影）考慮パラメータ (理論ポテンシャル計算用)
# ---------------------------------------------------------
MOUNTAIN_ELEVATION_THRESHOLD_DEG = 3.0

# ---------------------------------------------------------
# eライフプラン 時間帯＆買電単価判定関数
# ---------------------------------------------------------
def get_e_life_price(dt):
    month = dt.month
    day = dt.day
    weekday = dt.weekday() # 0:月, 1:火, ... 5:土, 6:日
    
    is_weekend_or_holiday = False
    
    # 土日判定
    if weekday in [5, 6]:
        is_weekend_or_holiday = True
    # 年末年始判定 (1/1~1/3, 12/29~12/31)
    elif (month == 1 and day <= 3) or (month == 12 and day >= 29):
        is_weekend_or_holiday = True
    # 固定祝日等
    elif (month, day) in [
        (1, 1), (1, 12), (2, 11), (2, 23), (3, 20), (3, 21), 
        (4, 29), (5, 3), (5, 4), (5, 5), (7, 20), (8, 11), 
        (9, 15), (9, 22), (9, 23), (10, 13), (11, 3), (11, 23)
    ]:
        is_weekend_or_holiday = True

    hour = dt.hour

    # ナイトタイム: 毎日 23:00 〜 8:00
    if hour >= 23 or hour < 8:
        return PRICE_NIGHTTIME
    
    # 休日・祝日の 8:00 〜 23:00 はすべて @ホームタイム
    if is_weekend_or_holiday:
        return PRICE_HOMETIME
    
    # 平日の 8:00 〜 23:00 の内訳
    if 10 <= hour < 17:
        return PRICE_DAYTIME    # デイタイム (10:00 〜 17:00)
    else:
        return PRICE_HOMETIME   # @ホームタイム (8:00〜10:00, 17:00〜23:00)


# ---------------------------------------------------------
# 太陽位置およびパネル受光強度計算関数
# ---------------------------------------------------------
def get_solar_elevation(dt, lat=LATITUDE, lon=LONGITUDE):
    """指定日時の太陽高度（度）を返す"""
    day_of_year = dt.timetuple().tm_yday
    
    declination_deg = 23.45 * math.sin(math.radians(360 / 365.0 * (284 + day_of_year)))
    declination_rad = math.radians(declination_deg)
    
    b = math.radians((360 / 365.0) * (day_of_year - 81))
    eot = 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)
    
    lstm = 135.0  # JST
    time_offset = 4.0 * (lon - lstm) + eot
    time_hours = dt.hour + dt.minute / 60.0 + dt.second / 3600.0
    solar_time_hours = time_hours + time_offset / 60.0
    
    hour_angle_deg = (solar_time_hours - 12.0) * 15.0
    hour_angle_rad = math.radians(hour_angle_deg)
    
    lat_rad = math.radians(lat)
    
    sin_elevation = (math.sin(lat_rad) * math.sin(declination_rad) +
                     math.cos(lat_rad) * math.cos(declination_rad) * math.cos(hour_angle_rad))
    sin_elevation = max(-1.0, min(1.0, sin_elevation))
    return math.degrees(math.asin(sin_elevation))


def get_raw_cos_incidence(dt, lat=LATITUDE, lon=LONGITUDE, tilt=PANEL_TILT_DEG, panel_azimuth=PANEL_AZIMUTH_DEG):
    """パネルへの入射角の余弦 (0.0 〜 1.0) を返す"""
    elevation_deg = get_solar_elevation(dt, lat, lon)
    
    if elevation_deg <= 0:
        return 0.0
    else:
        day_of_year = dt.timetuple().tm_yday
        declination_deg = 23.45 * math.sin(math.radians(360 / 365.0 * (284 + day_of_year)))
        declination_rad = math.radians(declination_deg)
        
        b = math.radians((360 / 365.0) * (day_of_year - 81))
        eot = 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)
        lstm = 135.0
        time_offset = 4.0 * (lon - lstm) + eot
        time_hours = dt.hour + dt.minute / 60.0 + dt.second / 3600.0
        solar_time_hours = time_hours + time_offset / 60.0
        hour_angle_deg = (solar_time_hours - 12.0) * 15.0
        hour_angle_rad = math.radians(hour_angle_deg)
        lat_rad = math.radians(lat)

        cos_azimuth = (math.sin(declination_rad) * math.cos(lat_rad) - 
                       math.cos(declination_rad) * math.sin(lat_rad) * math.cos(hour_angle_rad)) / math.cos(math.radians(elevation_deg))
        cos_azimuth = max(-1.0, min(1.0, cos_azimuth))
        
        azimuth_rad = math.acos(cos_azimuth)
        if hour_angle_deg > 0:
            azimuth_rad = 2 * math.pi - azimuth_rad
        
        tilt_rad = math.radians(tilt)
        panel_azimuth_rad = math.radians(panel_azimuth)
        
        cos_incidence = (math.sin(math.radians(elevation_deg)) * math.cos(tilt_rad) + 
                         math.cos(math.radians(elevation_deg)) * math.sin(tilt_rad) * math.cos(azimuth_rad - panel_azimuth_rad))
                         
        return max(0.0, cos_incidence)


# ---------------------------------------------------------
# 1. パワコンデータの読み込み
# ---------------------------------------------------------
csv_path = os.environ.get('CSV_FILENAME', 'パワコン_2026.csv')
if not os.path.exists(csv_path):
    print(f"Error: {csv_path} が見つかりません。")
    exit(1)

try:
    df = pd.read_csv(csv_path, encoding='utf-8')
except:
    df = pd.read_csv(csv_path, encoding='shift_jis')

df['日時'] = pd.to_datetime(df['年月日'] + ' ' + df['時刻'])

# ---------------------------------------------------------
# 2. アメダスデータの読み込みと前処理
# ---------------------------------------------------------
amedas_path = os.environ.get('AMEDAS_FILENAME', 'アメダス_2026.csv')
if os.path.exists(amedas_path):
    try:
        header_row = 0
        with open(amedas_path, 'r', encoding='cp932', errors='ignore') as f:
            for idx, line in enumerate(f):
                if '年月日時' in line or '日時' in line or '年月日' in line:
                    header_row = idx
                    break
        
        df_amedas = pd.read_csv(amedas_path, encoding='cp932', skiprows=header_row)
    except Exception:
        df_amedas = pd.read_csv(amedas_path, encoding='utf-8', skiprows=5)

    df_amedas.columns = [str(c).strip() for c in df_amedas.columns]

    date_col = next((c for c in df_amedas.columns if '日時' in c or '年月' in c or '時間' in c), df_amedas.columns[0])
    sun_col = next((c for c in df_amedas.columns if '日照' in c), None)

    if sun_col:
        df_amedas['日時'] = pd.to_datetime(df_amedas[date_col], errors='coerce')
        df_amedas = df_amedas.dropna(subset=['日時']).copy()
        df_amedas[sun_col] = pd.to_numeric(df_amedas[sun_col], errors='coerce').fillna(0)

        # 1時間遅れにシフト
        df_amedas['日時_shifted'] = df_amedas['日時'] - pd.Timedelta(hours=1)

        # 30分データへのマッチング
        df = df.sort_values('日時')
        df_amedas = df_amedas.sort_values('日時_shifted')

        df = pd.merge_asof(
            df,
            df_amedas[['日時_shifted', sun_col]],
            left_on='日時',
            right_on='日時_shifted',
            direction='nearest',
            tolerance=pd.Timedelta('1hour')
        )
        
        # アメダス実測値（生の日照時間）とデータ存在フラグ
        df['amedas_exists'] = df[sun_col].notna()
        df['amedas_sun_raw'] = df[sun_col].fillna(0.0)
    else:
        df['amedas_exists'] = False
        df['amedas_sun_raw'] = 0.0
else:
    df['amedas_exists'] = False
    df['amedas_sun_raw'] = 0.0

# ---------------------------------------------------------
# 3. 理論上の日照ポテンシャル算出と晴天率（真の係数）の算出
# ---------------------------------------------------------
# 生の受光係数 (0.0 〜 1.0)
df['raw_受光係数'] = df['日時'].apply(get_raw_cos_incidence)

# 各時刻の太陽高度を算出
df['太陽高度'] = df['日時'].apply(get_solar_elevation)

# 【ご提案ロジック】各点ごとの「理論上の日照可能ポテンシャル」を算出
# 山影しきい値を超える太陽高度があり、かつ受光ポテンシャルがあるコマをベースにする
def calc_theoretical_potential(row):
    elevation = row['太陽高度']
    coef = row['raw_受光係数']
    # 山影内（しきい値以下）や地平線以下はポテンシャル 0、それ以外は受光係数を基準とした理論最大値（最大1.0 = 60分相当）
    if elevation <= MOUNTAIN_ELEVATION_THRESHOLD_DEG or coef <= 0.0:
        return 0.0
    return coef

df['理論ポテンシャル'] = df.apply(calc_theoretical_potential, axis=1)

# アメダス実績値の全体最大値（あるいは正規化スケール）を把握し、実績日照時間を「比率（0〜1）」に変換
max_amedas_val = df['amedas_sun_raw'].max() if df['amedas_sun_raw'].max() > 0 else 1.0
df['amedas_ratio'] = (df['amedas_sun_raw'] / max_amedas_val).clip(0, 1.0)

# 【晴天率の算出】 アメダス実績比率 ÷ 理論ポテンシャル （分母が0またはアメダスデータがない場合は0）
def calc_true_clearness(row):
    if not row['amedas_exists'] or row['理論ポテンシャル'] <= 0.0:
        return 0.0
    
    # 晴天率 = アメダス実績 / 理論ポテンシャル (最大1.0 = 100%)
    ratio = row['amedas_ratio'] / row['理論ポテンシャル']
    return min(1.0, max(0.0, ratio))

df['真の晴天率'] = df.apply(calc_true_clearness, axis=1)

# 実質日照強度_% (0 〜 100%) = 真の晴天率 × 受光係数 × 100
df['実質日照強度_%'] = df['真の晴天率'] * df['raw_受光係数'] * 100.0

# 第1軸 (0.0 〜 3.0) スケールへの換算
df['日照強度_軸1'] = (df['実質日照強度_%'] / 100.0) * 3.0
df['受光強度_軸1'] = df['raw_受光係数'] * 3.0

df['日照強度_%'] = df['実質日照強度_%'].round(1)
df['受光強度_%'] = (df['raw_受光係数'] * 100.0).round(1)

df['日付'] = df['日時'].dt.strftime('%Y-%m-%d')
df['時刻_str'] = df['日時'].dt.strftime('%H:%M')
df['年月'] = df['日時'].dt.strftime('%Y-%m')
df['日時_str'] = df['日時'].dt.strftime('%Y-%m-%d %H:%M')

# 30分ごとの買電単価・コスト計算
df['買電単価'] = df['日時'].apply(get_e_life_price)
df['買電コスト'] = df['買電電力量[kWh]'] * df['買電単価']


# ---------------------------------------------------------
# 4. JSONデータの作成
# ---------------------------------------------------------
full_day_time_slots = [f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 30)]

# (A) 日次データ
dates = sorted(list(df['日付'].unique()), reverse=True)
daily_data = {}
for date_str in dates:
    sub_df = df[df['日付'] == date_str].copy()
    full_day_df = pd.DataFrame({'時刻_str': full_day_time_slots})
    
    date_dt = pd.to_datetime(date_str)
    full_day_df['dt'] = full_day_df['時刻_str'].apply(lambda t: pd.to_datetime(f"{date_str} {t}"))
    full_day_df['calc_受光係数'] = full_day_df['dt'].apply(get_raw_cos_incidence)
    full_day_df['calc_受光強度_軸1'] = (full_day_df['calc_受光係数'] * 3.0).round(3)
    full_day_df['calc_受光強度_%'] = (full_day_df['calc_受光係数'] * 100.0).round(1)
    
    merged_df = pd.merge(full_day_df, sub_df, on='時刻_str', how='left')
    
    gen_sum = sub_df['発電電力量[kWh]'].sum()
    buy_sum = sub_df['買電電力量[kWh]'].sum()
    sell_sum = sub_df['売電電力量[kWh]'].sum()
    cons_sum = sub_df['消費電力量[kWh]'].sum()
    
    self_sufficiency = ((cons_sum - buy_sum) / cons_sum * 100) if cons_sum > 0 else 0
    buy_cost = sub_df['買電コスト'].sum()
    sell_income = sell_sum * SELL_PRICE_PER_KWH
    
    def to_js_list(series):
        return [None if pd.isna(x) else x for x in series]

    elevation_list = []
    elevation_pct_list = []
    for idx, row in merged_df.iterrows():
        if pd.notna(row['受光強度_軸1']):
            elevation_list.append(row['受光強度_軸1'])
            elevation_pct_list.append(row['受光強度_%'])
        else:
            elevation_list.append(row['calc_受光強度_軸1'])
            elevation_pct_list.append(row['calc_受光強度_%'])

    daily_data[date_str] = {
        'time': merged_df['時刻_str'].tolist(),
        'generation': to_js_list(merged_df['発電電力量[kWh]']),
        'buy': to_js_list(merged_df['買電電力量[kWh]']),
        'discharging': to_js_list(merged_df['放電電力量[kWh]']),
        'consumption': to_js_list(-merged_df['消費電力量[kWh]']),
        'sell': to_js_list(-merged_df['売電電力量[kWh]']),
        'charging': to_js_list(-merged_df['充電電力量[kWh]']),
        'soc': to_js_list(merged_df['蓄電残量(SOC)[%]']),
        'elevation': elevation_list,
        'elevation_pct': elevation_pct_list,
        'sunshine': to_js_list(merged_df['日照強度_軸1'].round(3)),
        'sunshine_pct': to_js_list(merged_df['日照強度_%']),
        'summary': {
            'gen': round(gen_sum, 2),
            'buy': round(buy_sum, 2),
            'sell': round(sell_sum, 2),
            'cons': round(cons_sum, 2),
            'net_power': round(sell_sum - buy_sum, 2),
            'self_ratio': round(max(0, min(100, self_sufficiency)), 1),
            'buy_cost': round(buy_cost),
            'sell_income': round(sell_income),
            'net_cost': round(sell_income - buy_cost),
            'is_monthly': False
        }
    }

# (B) 月次データ
months = sorted(list(df['年月'].unique()), reverse=True)
monthly_data = {}
for month_str in months:
    sub_df = df[df['年月'] == month_str]
    
    gen_sum = sub_df['発電電力量[kWh]'].sum()
    buy_sum = sub_df['買電電力量[kWh]'].sum()
    sell_sum = sub_df['売電電力量[kWh]'].sum()
    cons_sum = sub_df['消費電力量[kWh]'].sum()
    
    self_sufficiency = ((cons_sum - buy_sum) / cons_sum * 100) if cons_sum > 0 else 0
    buy_cost_usage = sub_df['買電コスト'].sum()
    total_buy_cost = buy_cost_usage + BASIC_CHARGE_PER_MONTH
    sell_income = sell_sum * SELL_PRICE_PER_KWH
    
    monthly_data[month_str] = {
        'datetime': sub_df['日時_str'].tolist(),
        'generation': sub_df['発電電力量[kWh]'].tolist(),
        'buy': sub_df['買電電力量[kWh]'].tolist(),
        'discharging': sub_df['放電電力量[kWh]'].tolist(),
        'consumption': (-sub_df['消費電力量[kWh]']).tolist(),
        'sell': (-sub_df['売電電力量[kWh]']).tolist(),
        'charging': (-sub_df['充電電力量[kWh]']).tolist(),
        'soc': sub_df['蓄電残量(SOC)[%]'].tolist(),
        'elevation': sub_df['受光強度_軸1'].round(3).tolist(),
        'elevation_pct': sub_df['受光強度_%'].tolist(),
        'sunshine': sub_df['日照強度_軸1'].round(3).tolist(),
        'sunshine_pct': sub_df['日照強度_%'].tolist(),
        'summary': {
            'gen': round(gen_sum, 1),
            'buy': round(buy_sum, 1),
            'sell': round(sell_sum, 1),
            'cons': round(cons_sum, 1),
            'net_power': round(sell_sum - buy_sum, 1),
            'self_ratio': round(max(0, min(100, self_sufficiency)), 1),
            'buy_cost': round(total_buy_cost),
            'basic_charge': round(BASIC_CHARGE_PER_MONTH, 2),
            'sell_income': round(sell_income),
            'net_cost': round(sell_income - total_buy_cost),
            'is_monthly': True
        }
    }

json_daily_data = json.dumps(daily_data, ensure_ascii=False)
json_dates = json.dumps(dates, ensure_ascii=False)
json_monthly_data = json.dumps(monthly_data, ensure_ascii=False)
json_months = json.dumps(months, ensure_ascii=False)

# ---------------------------------------------------------
# 5. HTMLテンプレートの作成
# ---------------------------------------------------------
html_template = """<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <meta name="theme-color" content="#0f172a">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="default">
    <title>太陽光発電 収支モニタリング</title>
    <link rel="manifest" href="./manifest.json">
    <link rel="apple-touch-icon" href="solar_dashboard_icon_light.png">
    <link rel="icon" type="image/png" href="solar_dashboard_icon_light.png">
    <script src="https://cdn.plot.ly/plotly-2.27.0.min.js"></script>
    <style>

        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
            margin: 0;
            padding: 10px;
            background-color: #f4f7f9;
            color: #333;
        }
        .container {
            max-width: 1100px;
            margin: 0 auto;
        }
        .card {
            background: #fff;
            padding: 15px 8px;
            border-radius: 12px;
            box-shadow: 0 4px 12px rgba(0,0,0,0.05);
            margin-bottom: 20px;
        }
        h1 {
            font-size: 1.4rem;
            margin-top: 0;
            color: #2c3e50;
            text-align: center;
        }
        .tabs {
            display: flex;
            justify-content: center;
            gap: 10px;
            margin-bottom: 15px;
        }
        .tab-btn {
            padding: 10px 18px;
            font-size: 0.95rem;
            font-weight: bold;
            border: none;
            border-radius: 8px;
            background-color: #e0e6ed;
            color: #555;
            cursor: pointer;
            transition: all 0.2s;
        }
        .tab-btn.active {
            background-color: #3498db;
            color: #fff;
            box-shadow: 0 2px 6px rgba(52, 152, 219, 0.4);
        }
        .controls {
            display: flex;
            justify-content: center;
            align-items: center;
            gap: 10px;
            margin-bottom: 12px;
        }
        select {
            padding: 8px 16px;
            font-size: 1rem;
            border-radius: 8px;
            border: 1px solid #ccc;
            background-color: #fff;
        }

        .summary-grid {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 8px;
            margin-bottom: 15px;
            padding: 10px;
            background: #f8fafc;
            border-radius: 8px;
            border: 1px solid #e2e8f0;
        }
        .summary-card {
            background: #ffffff;
            padding: 8px 6px;
            border-radius: 6px;
            text-align: center;
            box-shadow: 0 1px 3px rgba(0,0,0,0.05);
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: center;
        }
        
        .summary-card .label {
            font-size: 0.75rem;
            color: #64748b;
            font-weight: bold;
            margin-bottom: 2px;
            white-space: nowrap;
        }
        .summary-card .val {
            font-size: 1.05rem;
            font-weight: bold;
            color: #1e293b;
        }
        .summary-card .sub-val {
            font-size: 0.72rem;
            font-weight: bold;
        }
        .summary-card .sub-val.cost { color: #e74c3c; }
        .summary-card .sub-val.income { color: #2ecc71; }
        .summary-card .note {
            font-size: 0.65rem;
            color: #94a3b8;
            margin-top: 1px;
        }

        .custom-legend {
            display: flex;
            flex-wrap: wrap;
            justify-content: center;
            gap: 10px;
            margin-bottom: 15px;
            padding: 10px;
            background: #f8fafc;
            border-radius: 8px;
            font-size: 0.8rem;
            font-weight: bold;
        }
        .legend-item {
            display: flex;
            align-items: center;
            gap: 4px;
        }
        .legend-color {
            width: 12px;
            height: 12px;
            border-radius: 3px;
        }

        .chart-layout-wrapper {
            display: flex;
            width: 100%;
            position: relative;
            background: #fff;
        }
        .yaxis-fixed-left {
            width: 55px;
            flex-shrink: 0;
            z-index: 10;
            background: #fff;
        }
        .yaxis-fixed-right {
            width: 55px;
            flex-shrink: 0;
            z-index: 10;
            background: #fff;
        }
        .chart-scroll-center {
            flex-grow: 1;
            overflow-x: auto;
            -webkit-overflow-scrolling: touch;
            touch-action: pan-x pan-y;
        }
        .chart-inner-content {
            min-width: 100%;
        }

        .tab-content {
            display: none;
        }
        .tab-content.active {
            display: block;
        }

        @media (max-width: 600px) {
            body { padding: 5px; }
            .card { padding: 10px 4px; }
            .yaxis-fixed-left, .yaxis-fixed-right { width: 48px; }
            .summary-grid { gap: 5px; padding: 5px; }
            .summary-card .val { font-size: 0.90rem; }
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="card">
            <h1>☀️ 太陽光発電 収支モニタリング</h1>
            
            <div class="tabs">
                <button class="tab-btn active" onclick="switchTab('daily')">日次 (24時間)</button>
                <button class="tab-btn" onclick="switchTab('monthly')">月次 (31日間・30分刻み)</button>
            </div>

            <div class="custom-legend" id="sharedLegend">
                <div class="legend-item"><div class="legend-color" style="background: rgba(255, 223, 0, 0.6); border: 1px solid #f1c40f;"></div>日照強度 (アメダス)</div>
                <div class="legend-item"><div class="legend-color" style="background: #2ecc71;"></div>発電(+)</div>
                <div class="legend-item"><div class="legend-color" style="background: #1e8449;"></div>放電(+)</div>
                <div class="legend-item"><div class="legend-color" style="background: #e74c3c;"></div>買電(+)</div>
                <div class="legend-item"><div class="legend-color" style="background: #e67e22;"></div>消費(-)</div>
                <div class="legend-item"><div class="legend-color" style="background: #3498db;"></div>充電(-)</div>
                <div class="legend-item"><div class="legend-color" style="background: #8e44ad;"></div>売電(-)</div>
                <div class="legend-item"><div class="legend-color" style="background: #2c3e50;"></div>蓄電SOC[%]</div>
                <div class="legend-item"><div class="legend-color" style="background: #f39c12;"></div>受光強度(10:30ピーク/25°)</div>
            </div>

            <!-- 日次コンテンツ -->
            <div id="dailyTab" class="tab-content active">
                <div class="controls">
                    <label for="dateSelect"><strong>日付選択:</strong></label>
                    <select id="dateSelect" onchange="updateDailyChart()"></select>
                </div>
                
                <div class="summary-grid" id="dailySummary"></div>

                <div class="chart-layout-wrapper">
                    <div id="dailyYLeft" class="yaxis-fixed-left"></div>
                    <div class="chart-scroll-center">
                        <div id="dailyChartCenter" style="width: 100%; height: 460px;"></div>
                    </div>
                    <div id="dailyYRight" class="yaxis-fixed-right"></div>
                </div>
            </div>

            <!-- 月次コンテンツ -->
            <div id="monthlyTab" class="tab-content">
                <div class="controls">
                    <label for="monthSelect"><strong>年月選択:</strong></label>
                    <select id="monthSelect" onchange="updateMonthlyChart()"></select>
                </div>

                <div class="summary-grid" id="monthlySummary"></div>

                <div class="chart-layout-wrapper">
                    <div id="monthlyYLeft" class="yaxis-fixed-left"></div>
                    <div class="chart-scroll-center">
                        <div id="monthlyChartInner" class="chart-inner-content">
                            <div id="monthlyChartCenter" style="height: 460px;"></div>
                        </div>
                    </div>
                    <div id="monthlyYRight" class="yaxis-fixed-right"></div>
                </div>
            </div>

        </div>
    </div>

    <script>
        const rawDailyData = __JSON_DAILY_DATA__;
        const dates = __JSON_DATES__;
        const rawMonthlyData = __JSON_MONTHLY_DATA__;
        const months = __JSON_MONTHS__;

        const colors = {
            gen: '#2ecc71',
            discharge: '#1e8449',
            buy: '#e74c3c',
            cons: '#e67e22',
            charge: '#3498db',
            sell: '#8e44ad',
            soc: '#2c3e50',
            elevation: '#f39c12',
            sunshineFill: 'rgba(255, 223, 0, 0.25)',
            sunshineLine: 'rgba(241, 196, 15, 0.6)'
        };

        const dailyTickVals = ['00:00', '02:00', '04:00', '06:00', '08:00', '10:00', '12:00', '14:00', '16:00', '18:00', '20:00', '22:00'];

        const dateSelect = document.getElementById('dateSelect');
        dates.forEach(d => {
            const opt = document.createElement('option');
            opt.value = d;
            opt.textContent = d;
            dateSelect.appendChild(opt);
        });

        const monthSelect = document.getElementById('monthSelect');
        months.forEach(m => {
            const opt = document.createElement('option');
            opt.value = m;
            opt.textContent = m;
            monthSelect.appendChild(opt);
        });

        function switchTab(tabName) {
            document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
            document.querySelectorAll('.tab-content').forEach(content => content.classList.remove('active'));

            if (tabName === 'daily') {
                document.querySelectorAll('.tab-btn')[0].classList.add('active');
                document.getElementById('dailyTab').classList.add('active');
                updateDailyChart();
            } else {
                document.querySelectorAll('.tab-btn')[1].classList.add('active');
                document.getElementById('monthlyTab').classList.add('active');
                updateMonthlyChart();
            }
        }

        function renderSummary(containerId, summary) {
            const el = document.getElementById(containerId);
            
            const netPowerSign = summary.net_power > 0 ? '+' : '';
            const netCostSign = summary.net_cost > 0 ? '+' : '';
            const netCostClass = summary.net_cost >= 0 ? 'income' : 'cost';

            const buyNote = summary.is_monthly ? `<div class="note">(基本料 ¥${summary.basic_charge.toLocaleString()}込)</div>` : `<div class="note">(eライフ従量計算)</div>`;
            const netNote = summary.is_monthly ? `<div class="note">(基本料考慮後)</div>` : ``;

            el.innerHTML = `
                <div class="summary-card">
                    <div class="label">総発電量</div>
                    <div class="val" style="color: #2ecc71;">${summary.gen.toLocaleString()} <span style="font-size:0.7rem;">kWh</span></div>
                </div>
                <div class="summary-card">
                    <div class="label">総買電量</div>
                    <div class="val" style="color: #e74c3c;">${summary.buy.toLocaleString()} <span style="font-size:0.7rem;">kWh</span></div>
                    <div class="sub-val cost">¥${summary.buy_cost.toLocaleString()}</div>
                    ${buyNote}
                </div>
                <div class="summary-card">
                    <div class="label">電力自給率</div>
                    <div class="val" style="color: #27ae60;">${summary.self_ratio}%</div>
                </div>
                <div class="summary-card">
                    <div class="label">総消費量</div>
                    <div class="val" style="color: #e67e22;">${summary.cons.toLocaleString()} <span style="font-size:0.7rem;">kWh</span></div>
                </div>
                <div class="summary-card">
                    <div class="label">総売電量</div>
                    <div class="val" style="color: #8e44ad;">${summary.sell.toLocaleString()} <span style="font-size:0.7rem;">kWh</span></div>
                    <div class="sub-val income">¥${summary.sell_income.toLocaleString()}</div>
                </div>
                <div class="summary-card">
                    <div class="label">電力収支 (売-買)</div>
                    <div class="val" style="color: #2c3e50;">${netPowerSign}${summary.net_power.toLocaleString()} <span style="font-size:0.7rem;">kWh</span></div>
                    <div class="sub-val ${netCostClass}">${netCostSign}¥${summary.net_cost.toLocaleString()}</div>
                    ${netNote}
                </div>
            `;
        }

        function getPowerRange(data) {
            let maxPos = 0;
            let maxNeg = 0;
            for (let i = 0; i < data.time.length; i++) {
                let posSum = (data.generation[i] || 0) + (data.discharging[i] || 0) + (data.buy[i] || 0);
                let negSum = Math.abs((data.consumption[i] || 0) + (data.charging[i] || 0) + (data.sell[i] || 0));
                if (posSum > maxPos) maxPos = posSum;
                if (negSum > maxNeg) maxNeg = negSum;
            }
            let limit = Math.ceil(Math.max(maxPos, maxNeg, 3.0) * 1.05 * 10) / 10;
            return [-limit, limit];
        }

        function getPowerRangeMonthly(data) {
            let maxPos = 0;
            let maxNeg = 0;
            for (let i = 0; i < data.datetime.length; i++) {
                let posSum = (data.generation[i] || 0) + (data.discharging[i] || 0) + (data.buy[i] || 0);
                let negSum = Math.abs((data.consumption[i] || 0) + (data.charging[i] || 0) + (data.sell[i] || 0));
                if (posSum > maxPos) maxPos = posSum;
                if (negSum > maxNeg) maxNeg = negSum;
            }
            let limit = Math.ceil(Math.max(maxPos, maxNeg, 3.0) * 1.05 * 10) / 10;
            return [-limit, limit];
        }

        function updateDailyChart() {
            const selectedDate = dateSelect.value;
            const data = rawDailyData[selectedDate];
            if (!data) return;

            renderSummary('dailySummary', data.summary);

            const yRange = getPowerRange(data);

            Plotly.newPlot('dailyYLeft', [], {
                margin: { t: 40, r: 0, l: 45, b: 80 },
                height: 460,
                yaxis: { title: '電力量 [kWh]', range: yRange, fixedrange: true, zeroline: true, zerolinewidth: 2, zerolinecolor: '#333' },
                xaxis: { visible: false, fixedrange: true }
            }, { displayModeBar: false });

            Plotly.newPlot('dailyYRight', [], {
                margin: { t: 40, r: 45, l: 0, b: 80 },
                height: 460,
                yaxis: { title: '蓄電SOC [%]', range: [0, 100], side: 'right', fixedrange: true, showgrid: false },
                xaxis: { visible: false, fixedrange: true }
            }, { displayModeBar: false });

            const customSunshineHover = data.time.map((t, idx) => data.sunshine_pct[idx] !== null ? `${t}<br>日照強度: ${data.sunshine_pct[idx]}%` : `${t}<br>日照強度: -`);
            const customElevationHover = data.time.map((t, idx) => `${t}<br>受光強度: ${data.elevation_pct[idx]}%`);

            const traces = [
                {
                    x: data.time,
                    y: data.sunshine,
                    name: '日照強度 (サニーイエロー)',
                    type: 'scatter',
                    mode: 'lines',
                    fill: 'tozeroy',
                    fillcolor: colors.sunshineFill,
                    line: { color: colors.sunshineLine, width: 1 },
                    hovertext: customSunshineHover,
                    hoverinfo: 'text',
                    connectgaps: false
                },
                { x: data.time, y: data.generation, name: '発電(+)', type: 'bar', marker: { color: colors.gen } },
                { x: data.time, y: data.discharging, name: '放電(+)', type: 'bar', marker: { color: colors.discharge } },
                { x: data.time, y: data.buy, name: '買電(+)', type: 'bar', marker: { color: colors.buy } },
                { x: data.time, y: data.consumption, name: '消費(-)', type: 'bar', marker: { color: colors.cons } },
                { x: data.time, y: data.charging, name: '充電(-)', type: 'bar', marker: { color: colors.charge } },
                { x: data.time, y: data.sell, name: '売電(-)', type: 'bar', marker: { color: colors.sell } },
                { x: data.time, y: data.soc, name: '蓄電SOC[%]', type: 'scatter', mode: 'lines+markers', yaxis: 'y2', line: { color: colors.soc, width: 2 }, marker: { size: 4 }, connectgaps: false },
                { 
                    x: data.time, 
                    y: data.elevation, 
                    name: '受光強度', 
                    type: 'scatter', 
                    mode: 'lines', 
                    line: { color: colors.elevation, width: 2, dash: 'dot' },
                    hovertext: customElevationHover,
                    hoverinfo: 'text'
                }
            ];

            const layout = {
                title: selectedDate + ' (30分粒度)',
                margin: { t: 40, r: 10, l: 10, b: 80 },
                height: 460,
                showlegend: false,
                dragmode: false,
                xaxis: { 
                    title: '時刻', 
                    tickangle: -45, 
                    tickvals: dailyTickVals,
                    ticktext: dailyTickVals,
                    range: ['00:00', '23:30'],
                    fixedrange: true 
                },
                yaxis: { range: yRange, showticklabels: false, zeroline: true, zerolinewidth: 2, zerolinecolor: '#333', fixedrange: true },
                yaxis2: { range: [0, 100], side: 'right', overlaying: 'y', showticklabels: false, showgrid: false, fixedrange: true },
                barmode: 'relative',
                autosize: true
            };

            Plotly.newPlot('dailyChartCenter', traces, layout, { responsive: true, displayModeBar: false, scrollZoom: false });
        }

        function updateMonthlyChart() {
            const selectedMonth = monthSelect.value;
            const data = rawMonthlyData[selectedMonth];
            if (!data) return;

            renderSummary('monthlySummary', data.summary);

            const minWidth = Math.max(900, data.datetime.length * 5.625);
            document.getElementById('monthlyChartInner').style.width = minWidth + 'px';

            const yRange = getPowerRangeMonthly(data);

            Plotly.newPlot('monthlyYLeft', [], {
                margin: { t: 40, r: 0, l: 45, b: 90 },
                height: 460,
                yaxis: { title: '電力量 [kWh]', range: yRange, fixedrange: true, zeroline: true, zerolinewidth: 2, zerolinecolor: '#333' },
                xaxis: { visible: false, fixedrange: true }
            }, { displayModeBar: false });

            Plotly.newPlot('monthlyYRight', [], {
                margin: { t: 40, r: 45, l: 0, b: 90 },
                height: 460,
                yaxis: { title: '蓄電SOC [%]', range: [0, 100], side: 'right', fixedrange: true, showgrid: false },
                xaxis: { visible: false, fixedrange: true }
            }, { displayModeBar: false });

            const customSunshineHover = data.datetime.map((t, idx) => `${t}<br>日照強度: ${data.sunshine_pct[idx]}%`);
            const customElevationHover = data.datetime.map((t, idx) => `${t}<br>受光強度: ${data.elevation_pct[idx]}%`);

            const traces = [
                {
                    x: data.datetime,
                    y: data.sunshine,
                    name: '日照強度 (サニーイエロー)',
                    type: 'scatter',
                    mode: 'lines',
                    fill: 'tozeroy',
                    fillcolor: colors.sunshineFill,
                    line: { color: colors.sunshineLine, width: 1 },
                    hovertext: customSunshineHover,
                    hoverinfo: 'text'
                },
                { x: data.datetime, y: data.generation, name: '発電(+)', type: 'bar', marker: { color: colors.gen } },
                { x: data.datetime, y: data.discharging, name: '放電(+)', type: 'bar', marker: { color: colors.discharge } },
                { x: data.datetime, y: data.buy, name: '買電(+)', type: 'bar', marker: { color: colors.buy } },
                { x: data.datetime, y: data.consumption, name: '消費(-)', type: 'bar', marker: { color: colors.cons } },
                { x: data.datetime, y: data.charging, name: '充電(-)', type: 'bar', marker: { color: colors.charge } },
                { x: data.datetime, y: data.sell, name: '売電(-)', type: 'bar', marker: { color: colors.sell } },
                { x: data.datetime, y: data.soc, name: '蓄電SOC[%]', type: 'scatter', mode: 'lines', yaxis: 'y2', line: { color: colors.soc, width: 1.2 } },
                { 
                    x: data.datetime, 
                    y: data.elevation, 
                    name: '受光強度', 
                    type: 'scatter', 
                    mode: 'lines', 
                    line: { color: colors.elevation, width: 1.2, dash: 'dot' },
                    hovertext: customElevationHover,
                    hoverinfo: 'text'
                }
            ];

            const layout = {
                title: selectedMonth + ' 月間電力バランス (30分刻み)',
                margin: { t: 40, r: 10, l: 10, b: 90 },
                height: 460,
                showlegend: false,
                dragmode: false,
                bargap: 0.15,
                bargroupgap: 0,
                xaxis: { 
                    title: '日時 (MM/DD HH:MM)', 
                    tickangle: -45,
                    type: 'date',
                    dtick: 6 * 3600 * 1000,
                    tickformat: '%m/%d %H:%M',
                    fixedrange: true
                },
                yaxis: { range: yRange, showticklabels: false, zeroline: true, zerolinewidth: 2, zerolinecolor: '#333', fixedrange: true },
                yaxis2: { range: [0, 100], side: 'right', overlaying: 'y', showticklabels: false, showgrid: false, fixedrange: true },
                barmode: 'relative'
            };

              Plotly.newPlot('monthlyChartCenter', traces, layout, { responsive: true, displayModeBar: false, scrollZoom: false });
        }

        if (dates.length > 0) updateDailyChart();
    </script>
    <script>
        if ('serviceWorker' in navigator) {
            window.addEventListener('load', () => {
                navigator.serviceWorker.register('./sw.js').catch(() => {});
            });
        }
    </script>
</body>
</html>
"""

html_content = html_template.replace('__JSON_DAILY_DATA__', json_daily_data) \
                            .replace('__JSON_DATES__', json_dates) \
                            .replace('__JSON_MONTHLY_DATA__', json_monthly_data) \
                            .replace('__JSON_MONTHS__', json_months)

with open('index.html', 'w', encoding='utf-8') as f:
    f.write(html_content)

print("理論ポテンシャル基準の真の晴天率算出ロジックを組み込んだ完全版 index.html を生成しました！")