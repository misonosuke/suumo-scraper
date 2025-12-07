import requests
from bs4 import BeautifulSoup
import datetime
import time
import pandas as pd
import re
import boto3
import io
from dateutil import relativedelta as rdelta
import os

# S3の設定 (環境変数から取得するようにするのがベストですが、まずは直書きでもOK)
S3_BUCKET_NAME = "suumo-scraper"  # ← 作成したバケット名を入れてください
S3_FOLDER_NAME = "suumo_data/raw/"     # ← 保存先のフォルダ（プレフィックス）

def lambda_handler(event, context):
    print("job start")
    
    # 現在の日付と時刻を取得
    now = datetime.datetime.now()
    date_string = now.strftime("%Y-%m-%d")
    file_name = "suumo_bukken_mod_23"
    
    # SUUMO URL
    url = 'https://suumo.jp/jj/bukken/ichiran/JJ010FJ001/?ar=030&bs=011&ta=13&jspIdFlg=patternShikugun&sc=13101&sc=13102&sc=13103&sc=13104&sc=13105&sc=13113&sc=13106&sc=13107&sc=13108&sc=13118&sc=13121&sc=13122&sc=13123&sc=13109&sc=13110&sc=13111&sc=13112&sc=13114&sc=13115&sc=13120&sc=13116&sc=13117&sc=13119&kb=1&kt=9999999&mb=0&mt=9999999&ekTjCd=&ekTjNm=&tj=0&mn=051&cnb=0&cn=9999999'

    # ページ数取得
    try:
        result = requests.get(url)
        c = result.content
        soup = BeautifulSoup(c, "html.parser")
        body = soup.find("body")
        page_numbers = [int(a.text) for a in body.select(".pagination a") if a.text.isdigit()]
        num_pages = max(page_numbers) if page_numbers else 1
        print("ページ数＝", num_pages)
    except Exception as e:
        print(f"初期アクセスエラー: {e}")
        return {"statusCode": 500, "body": "Initial access failed"}

    # 全ページのURL作成
    urls = [url + ('&pn=' + str(i+1) if i != 0 else '') for i in range(num_pages)]
    
    data = []
    # ループ処理
    for target_url in urls:
        # print(target_url) # ログ削減のためコメントアウト推奨
        try:
            res = requests.get(target_url)
            soup = BeautifulSoup(res.content, "html.parser")
            summary = soup.find("div",{'id':'js-bukkenList'})
            if not summary:
                continue
            cassetteitems = summary.find_all("div",{'class':'dottable dottable--cassette'})
            
            for cas in cassetteitems:
                try:
                    # 基本情報の取得（元のロジックを維持）
                    subtitle = cas.find_all("dd", "dottable-vm")[0].string
                    location = cas.find_all("dd")[2].string
                    station = cas.find_all("dd")[3].string
                    yrs = cas.find_all("table", class_="dottable-fix")[1].select("dd")[1].string
                    value_elem = cas.find_all("span", class_="dottable-value")[0]
                    value = value_elem.string if value_elem else "0"
                    floor_plan = cas.find("table", "dottable-fix").select("dd")[1].string
                    area = cas.find("table", "dottable-fix").select("dd")[0].text
                    balcony = cas.find_all("table", "dottable-fix")[1].select("dd")[0].text
                    
                    data.append([subtitle, location, station, yrs, value, floor_plan, area, balcony])
                except Exception as e:
                    # 個別物件のエラーはスキップして続行
                    continue
            
            time.sleep(1) # スクレイピングのマナー
            
        except Exception as e:
            print(f"Page Error: {e}")

    # データフレーム作成
    df = pd.DataFrame(data, columns=['物件名','住所','最寄り駅','築年数', '価格','間取り','面積','バルコニーの広さ'])

    # --- 以下、データ加工ロジック (元のコードと同じ) ---
    if not df.empty:
        df['都県'] = df['住所'].apply(lambda x: re.split('[都県]', x)[0] if re.search('[都県]', x) else '')
        df['市区'] = df['住所'].apply(lambda x: re.split('[都県市区]', x)[1] if len(re.split('[都県市区]', x)) > 1 else '')

        def add_month(x):
            return x + "1月" if "月" not in str(x) else x

        def culc_age(target, dt_now):
            try:
                if not isinstance(target, str): return 0
                year, month = target.split("年")
                month = month.split("月")[0]
                d1 = datetime.date(int(year),int(month),1)
                d2 = datetime.date(dt_now.year,dt_now.month,dt_now.day)
                rd = rdelta.relativedelta(d2,d1)
                return (rd.years * 12) + rd.months
            except:
                return 0

        dt_now = datetime.datetime.now()
        df['築年数'] = df['築年数'].apply(add_month)
        df['築年月数'] = df['築年数'].apply(lambda x: culc_age(x, dt_now))

        def conver_val_raw(x):
             # 元のロジック: '価格(万円)'列用
            if not isinstance(x, str): return 0
            cleaned = re.sub(r"[^\d億万]", "", x)
            if '億' in cleaned and '万' in cleaned:
                b, m = cleaned.split('億', 1)
                m = m.split('万', 1)[0]
                val = int(b) * 10**8 + int(m) * 10**4
            elif '億' in cleaned:
                val = int(cleaned.split('億', 1)[0]) * 10**8
            elif '万' in cleaned:
                val = int(cleaned.split('万', 1)[0]) * 10**4
            else:
                val = int(cleaned) if cleaned else 0
            return val / 10**4
            
        df['価格(万円)'] = df['価格'].apply(conver_val_raw)

        # 文字列処理
        df['バルコニーの広さ'] = df['バルコニーの広さ'].astype(str).apply(lambda x: re.split('m', x)[0].replace("-","0"))
        df['面積'] = df['面積'].astype(str).apply(lambda x: re.split('m', x)[0].replace("-","0"))

        # 数値変換ロジック
        def convert_price(price_str):
            if not isinstance(price_str, str): return 0
            if '億' in price_str:
                parts = price_str.split('億')
                billion = float(parts[0])
                million = re.sub(r"[^\d]", "", parts[1])
                million = float(million) if million else 0
                return billion * 1e8 + million * 1e4
            else:
                million = re.sub(r"[^\d]", "", price_str)
                return float(million) * 1e4 if million else 0

        def convert_balcony_area(area_str):
            if not isinstance(area_str, str): return 0
            cleaned = area_str.replace('㎡', '')
            if '・' in cleaned:
                areas = cleaned.split('・')
                try:
                    return sum([float(a) for a in areas]) / len(areas)
                except: return 0
            else:
                try:
                    return float(cleaned)
                except: return 0

        df['価格'] = df['価格'].apply(convert_price)
        df['バルコニーの広さ'] = df['バルコニーの広さ'].apply(convert_balcony_area)
        df['面積'] = pd.to_numeric(df['面積'], errors='coerce').fillna(0)

        # 単価計算
        df['不動産単価（万／坪）'] = (df['価格(万円)'] / df['面積'] * 3.3).round().fillna(0).astype(int)

        # 間取り・駅
        df['間取り'] = df['間取り'].str.replace('1ワンルーム', '1RM').str.replace('ワンルーム', '1RM')
        # 正規表現が複雑なのでエラーハンドリング省略の簡易版
        try:
            df['路線'] = df['最寄り駅'].apply(lambda x: x.split('「')[0] if '「' in x else '')
            df['駅名'] = df['最寄り駅'].apply(lambda x: x.split('「')[1].split('」')[0] if '「' in x else '')
        except:
            pass
    # --- データ加工終了 ---

    # CSVをメモリバッファに書き込み
    csv_buffer = io.StringIO()
    df.to_csv(csv_buffer, index=False, encoding='utf-8-sig')
    
    # S3へアップロード
    s3 = boto3.client('s3')
    new_file_name = f"{file_name}_{date_string}.csv"
    key = f"{S3_FOLDER_NAME}{new_file_name}"
    
    print(f"Uploading to s3://{S3_BUCKET_NAME}/{key}")
    s3.put_object(Bucket=S3_BUCKET_NAME, Key=key, Body=csv_buffer.getvalue())

    print("job end")
    return {
        'statusCode': 200,
        'body': f'Successfully uploaded {new_file_name}'
    }