"""Fingrid sähköjärjestelmän tila -sivun uudelleen luonti. Tämä on backend, luodaan
htmlsivu.html tiedostolla sivu verkkoon. Config kertoo portin, sivun päivitystaajuuden.
Miro Haltia
miro.haltia.mh@gmail.com
Telegram: @JalluzJalluz


Vaadittavat pip asennukset: Flask, waitress, requests
"""
import requests
import time
from flask import Flask, render_template, jsonify, send_from_directory
from datetime import datetime, timedelta, UTC
from waitress import serve
import os, sys
import xml.etree.ElementTree as ET
from dotenv import load_dotenv


 # Määritetään käyttömuodn perusteella, mistä haetaan templatet jne.
if getattr(sys, 'frozen', False):
    # PyInstaller / exe -versio
    WORKING_DIR = os.path.dirname(sys.executable)
    DEBUGGING = False
else:
    # Normaali .py -versio
    WORKING_DIR = os.path.dirname(os.path.abspath(__file__))
    DEBUGGING = True

app = Flask(
    __name__,
    template_folder=os.path.join(WORKING_DIR, "templates")
)

 # Virhekoodit, joilla koitetaan toista API-avainta
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _get_fingrid(url, params, api_key, timeout=10):
    """

    :param url:
    :param params:
    :param api_key:
    :param timeout:
    :return:
    """
    headers = {"x-api-key": api_key}
    return requests.get(url, headers=headers, params=params, timeout=timeout)


def lataa_config(config_tiedosto=None):
    """Configin tsekkaus. Host, portti, primary ja secondary API-avain,
    spot-hinnan osoite, cache päivitysaikaväli, ajanmuoto (UTC)


    :param config_tiedosto: config.xml, default None, luodaan funktiota kutsuttaessa
    :return: koottu config-tiedot
    """

    # Määritetään polku, etsitään config
    if config_tiedosto is None:
        config_tiedosto = os.path.join(WORKING_DIR, "config.xml")

    if not os.path.exists(config_tiedosto):
        raise FileNotFoundError(f"config.xml ei löytynyt: {config_tiedosto}")
    
    env_polku = os.path.join(WORKING_DIR, ".env")
    load_dotenv(env_polku)

    # parsitaan puu kasaan
    tree = ET.parse(config_tiedosto)
    root = tree.getroot()

    # Etsitään päähaarat
    server = root.find("server")
    api = root.find("api")
    app = root.find("app")

    # Kootaan config kokoon
    config = {
        "host": server.findtext("host", "127.0.0.1"),
        "port": int(server.findtext("port", "5000")),

        "fingrid_key_primary": os.getenv("PRIMARY_KEY"),
        "fingrid_key_secondary": os.getenv("SECONDARY_KEY"),
        "spot_url": api.findtext("spot_url"),

        "cache_seconds": int(app.findtext("cache_seconds", "600")),
        "timezone": app.findtext("timezone", "UTC"),
        "html_file_name": app.findtext("html_file_name", "htmlsivu.html")
    }

    return config


# Ajetaan configin määritys
config = lataa_config()



def favicon():
    """Nettisivun kuvakkeen määritys"""
    return send_from_directory(
        app.template_folder,
        'favicon.ico',
        mimetype='image/vnd.microsoft.icon'
    )


# Graafin värien määritys
COLORS = {
    "nuclear": "#dcc81c",  # Ydinvoima (Keltainen)
    "wind": "#4d9d88",  # Tuulivoima (Turkoosi)
    "hydro": "#84c8f7",  # Vesivoima (Sininen)
    "solar": "#ffef62",  # Aurinkovoima (Kirkas keltainen)
    "chp_ind": "#6d838f",  # Teollisuus (Harmaa)
    "chp_heat": "#d5dde3",  # Kaukolämpö (Vaaleampi harmaa)
    "other": "#e5b2bb",  # Muu (Vaaleanpunertava)
    "reserve": "#d5121e",  # Tehoreservi (Tumma turkoosi)
    "storage": "#a15885",  # Varastot (Violetti)
    "price": "#e30613",  # Hinta (Punainen)
    "consumption": "#000000",  # Kulutus (Musta)
    "forecast": "#b1c0c9"  # Ennusteet (Harmaa täyttö)
}

# Tuotantomuotojen nimet, id, väri ylhäältä, avain nimi
PRODUCTION_SOURCES = [
    {"name": "Ydinvoima", "id": 188, "color": COLORS["nuclear"],
     "key": "nuclear"},
    {"name": "Yhteistuotanto (teollisuus)", "id": 202,
     "color": COLORS["chp_ind"], "key": "chp_ind"},
    {"name": "Yhteistuotanto (kaukolämpö)", "id": 201,
     "color": COLORS["chp_heat"], "key": "chp_heat"},
    {"name": "Muu tuotanto", "id": 205, "color": COLORS["other"],
     "key": "other"},
    {"name": "Tehoreservi", "id": 183, "color": COLORS["reserve"],
     "key": "reserve"},
    {"name": "Tuulivoima", "id": 181, "color": COLORS["wind"], "key": "wind"},
    {"name": "Aurinkovoima", "id": 248, "color": COLORS["solar"],
     "key": "solar"},
    {"name": "Vesivoima", "id": 191, "color": COLORS["hydro"], "key": "hydro"},
    {"name": "Sähkövarastot", "id": 296, "color": COLORS["storage"],
     "key": "storage"}
]

# Viivojen määritykset: Nimi, id, käytettävä y-akseli, piirtojärjestys, muut määritykset
OVERLAY_SOURCES = [
    # Kulutus (Historia)
    {"name": "Kulutus", "id": 193, "color": COLORS["consumption"],
     "type": "line", "yAxisID": "y", "stepped": False, "future": False,
     "stack": "consumption_line", "key": "consumption", "order": 2},

    # Kulutusennuste (Tulevaisuus)
    {"name": "Kulutusennuste", "id": 165, "color": COLORS["consumption"],
     "type": "line", "yAxisID": "y", "stepped": "after", "future": True,
     "filter_past": True, "stack": "consumption_line",
     "key": "consumption_forecast", "order": 3},

    # Tuotantoennuste (Tulevaisuus) - NYT MAALATTU ALUE (fill: True)
    {"name": "Tuotantoennuste", "id": 242, "color": COLORS["forecast"],
     "type": "line", "yAxisID": "y", "stepped": "after", "future": True,
     "filter_past": True, "fill": True, "stack": "prod_forecast_area",
     "key": "production_forecast", "order": 5},

    # Hinta (Spot)
    {"name": "Hinta", "id": "SPOT", "color": COLORS["price"], "type": "line",
     "yAxisID": "y1", "stepped": "before", "future": True,
     "key": "price", "order": 1}
]

# cachen ja viimeisimmän päivityksen luonti
cached_data = None
last_update = None



def fetch_fingrid_data(dataset_id, allow_future=False):
    """Haetaan fingridin dataa

    :param dataset_id: Haettavan datan ID
    :param allow_future: Jos tulevaiuus tieto: True, defualt False
    :return: saatu data
    """

    # Aloitusaika
    start_time = (datetime.now(UTC) - timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).isoformat()
    # Lopetusaika
    end_time = (datetime.now(UTC) + timedelta(days=2)).isoformat()

    # API-url osoite
    url = f"https://data.fingrid.fi/api/datasets/{dataset_id}/data"
    params = {"startTime": start_time, "endTime": end_time, "pageSize": 5000}

    # Primary ja secondary -avain configista
    primary = config.get("fingrid_key_primary")
    secondary = config.get("fingrid_key_secondary")

    if not primary:
        print("Fingrid primary API key puuttuu.")
        return []

    # 1) Yritetään primary-avaimella
    try:
        time.sleep(2) # Odotusaika hakujen välissä. Fingrid API-vaatii noin
        # 1-2 sek, jotta ei ylikuormitusta ja esto pamahda
        resp = _get_fingrid(url, params, primary, timeout=10)

        # Jos Fingrid palauttaa jonkun määritetellyistä virhekoodeista,
        # kokeillaan secondary-avainta
        if resp.status_code in RETRYABLE_STATUS and secondary:
            # Pieni backoff ennen toista avainta
            time.sleep(2)
            resp2 = _get_fingrid(url, params, secondary, timeout=10)
            resp2.raise_for_status()
            data = resp2.json().get("data", [])
        else:
            resp.raise_for_status()
            data = resp.json().get("data", [])

    except requests.RequestException as e:
        # Jos tuli esim. timeout/connection error, kokeillaan myös secondarya
        if secondary:
            try:
                time.sleep(2)
                resp2 = _get_fingrid(url, params, secondary, timeout=20)
                resp2.raise_for_status()
                data = resp2.json().get("data", [])
            except Exception as e2:
                print(f"Virhe datasetissä {dataset_id} (primary+secondary fail): {e2}")
                return []
        else:
            print(f"Virhe datasetissä {dataset_id} (primary fail): {e}")
            return []

    # Nykyinen aika ja luodaan lopullinen data lista
    now_utc = datetime.now(UTC).isoformat()
    final_data = []

    # Käydään läpi data ja jos kyseessä mennyttä tietoa, muokataan, muuten
    # lisätään normaalisti (menneet tuotannot vs tuotantoennustus jne.)
    for d in data:
        if not allow_future:
            if d["startTime"] <= now_utc:
                final_data.append({"x": d["startTime"], "y": d["value"]})
        else:
            final_data.append({"x": d["startTime"], "y": d["value"]})

    # Palautetaan haettu ja käsitelty data
    return final_data


def fetch_spot_price():
    """Sähkön (verollisen) hinnan haku erikseen, Fingrid ei tätä jostain syystä saa
    itse tätä kertoa (??)


    :return:
    """
    #Spot-hinnan API-url
    url = "https://api.spot-hinta.fi/TodayAndDayForward"


    try:
        # Haetaan hinnat
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        data = response.json()

        formatted_data = []

        # Lisätään aika-value, x-y
        for d in data:
            val = d['PriceWithTax'] * 1000
            start_time = d['DateTime']
            formatted_data.append({"x": start_time, "y": val})

        return formatted_data

    except Exception as e:
        print(f"Virhe hintahaussa: {e}")
        return []


def normalize_datasets(datasets):
    """Datasettien normalisointi

    :param datasets:
    :return:
    """

    # Aikaleimat
    all_timestamps = set()

    # Lisätään
    for ds in datasets:
        for point in ds['data']:
            all_timestamps.add(point['x'])


    # sortataan oikeaan järjestykseen
    sorted_times = sorted(list(all_timestamps))


    for ds in datasets:
        data_map = {p['x']: p['y'] for p in ds['data']}
        new_data = []
        last_val = 0
        if ds['data']: last_val = ds['data'][0]['y']

        for t in sorted_times:
            if t in data_map:
                val = data_map[t]
                last_val = val
            else:
                val = last_val
            new_data.append({'x': t, 'y': val})
        ds['data'] = new_data
    return datasets


@app.route('/')
def index():
    # index, eli html-sivun luovan .html tiedoston nimi
    return render_template(config.get("html_file_name"))


@app.route('/api/energy-data')
def get_energy_data():
    """

    :return:
    """
    global cached_data, last_update

    if cached_data and last_update and (
            datetime.now(UTC) - last_update).total_seconds() < config[
        "cache_seconds"]:
        return jsonify(cached_data)

    production_datasets = []

    # 1. Tuotanto (STACK: "production")
    for cfg in PRODUCTION_SOURCES:
        points = fetch_fingrid_data(cfg['id'], allow_future=False)
        production_datasets.append({
            "label": cfg['name'],
            "key": cfg['key'],  # Tunniste frontendille
            "data": points,
            "backgroundColor": cfg['color'],
            "borderColor": cfg['color'],
            "fill": True,
            "pointRadius": 0,
            "borderWidth": 0,
            "stack": "production",
            "yAxisID": "y",
            "order": 6
        })

    production_datasets = normalize_datasets(production_datasets)

    # 2. Viivat ja Ennusteet
    overlay_datasets = []
    now_str = datetime.now(UTC).isoformat()

    for cfg in OVERLAY_SOURCES:
        if cfg['id'] == "SPOT":
            points = fetch_spot_price()
        else:
            points = fetch_fingrid_data(cfg['id'],
                                        allow_future=cfg.get('future', False))
            if cfg.get('filter_past') is True:
                points = [p for p in points if p['x'] >= now_str]

        dataset_conf = {
            "label": cfg['name'],
            "key": cfg['key'],  # Tunniste frontendille
            "data": points,
            "borderColor": cfg['color'],
            "backgroundColor": cfg.get('fill') and cfg[
                'color'] or 'transparent',  # Täyttöväri jos fill: true
            "fill": cfg.get('fill', False),
            "type": "line",
            "pointRadius": 0,
            "hoverRadius": 0,  # Ei palloja
            "hitRadius": 10,
            "borderWidth": 2,
            "stepped": cfg.get('stepped', False),
            "yAxisID": cfg.get('yAxisID', 'y'),
            "stack": cfg.get('stack', 'default'),
            "order": cfg.get('order')
        }

        if 'dash' in cfg:
            dataset_conf["borderDash"] = cfg['dash']

        # Poistetaan reunaviiva jos kyseessä on täytetty alue (Tuotantomuodot ja -ennuste)
        if cfg.get('fill'):
            dataset_conf["borderWidth"] = 0

        overlay_datasets.append(dataset_conf)

    final_datasets = production_datasets + overlay_datasets
    cached_data = final_datasets
    last_update = datetime.now(UTC)

    return jsonify(final_datasets)


if __name__ == '__main__':

    if DEBUGGING:
        app.run(host=config["host"], port=config["port"]) #debug versio
    else:
        serve(app, host=config["host"], port=config["port"]) #tuotannon versio