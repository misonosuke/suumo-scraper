import pandas as pd
import boto3
import io
import requests
import os
import urllib.parse
import time

# 環境変数からキーを取得
GOOGLE_MAPS_API_KEY = os.environ.get('GOOGLE_MAPS_API_KEY')
S3_BUCKET_NAME = os.environ.get('S3_BUCKET_NAME', '')
OUTPUT_FOLDER = "suumo_data/processed/"

def get_lat_lon_google(address):
    try:
        url = "https://maps.googleapis.com/maps/api/geocode/json"
        clean_address = address.split(' ')[0].split('　')[0]
        
        params = {
            "address": clean_address,
            "key": GOOGLE_MAPS_API_KEY,
            "language": "ja"
        }
        
        res = requests.get(url, params=params, timeout=10)
        data = res.json()
        
        if data['status'] == 'OK' and len(data['results']) > 0:
            location = data['results'][0]['geometry']['location']
            return location['lat'], location['lng']
        elif data['status'] == 'ZERO_RESULTS':
            print(f"Not found: {clean_address}")
        else:
            print(f"Google Maps Error for {clean_address}: {data.get('status')}")
            
    except Exception as e:
        print(f"Error: {e}")
    return None, None

def lambda_handler(event, context):
    s3 = boto3.client('s3')
    for record in event['Records']:
        bucket = record['s3']['bucket']['name']
        key = urllib.parse.unquote_plus(record['s3']['object']['key'])
        print(f"Processing: {key}")
        
        response = s3.get_object(Bucket=bucket, Key=key)
        df = pd.read_csv(response['Body'])
        
        print("Starting geocoding with Google Maps...")
        lat_lon = df['住所'].apply(lambda x: pd.Series(get_lat_lon_google(x)))
        df['緯度'] = lat_lon[0]
        df['経度'] = lat_lon[1]
        
        csv_buffer = io.StringIO()
        df.to_csv(csv_buffer, index=False, encoding='utf-8-sig')
        
        file_name = os.path.basename(key)
        new_key = f"{OUTPUT_FOLDER}{file_name}"
        target_bucket = S3_BUCKET_NAME if S3_BUCKET_NAME else bucket

        s3.put_object(Bucket=target_bucket, Key=new_key, Body=csv_buffer.getvalue())
        print(f"Saved to: s3://{target_bucket}/{new_key}")
    return {'statusCode': 200, 'body': 'Complete'}
