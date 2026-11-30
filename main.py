from datetime import datetime, timezone, timedelta
from typing import Optional
import os
import requests
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

app = FastAPI(title="LELESmart Integrated Backend + Firebase")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

WIB = timezone(timedelta(hours=7))

# ==================== KONFIGURASI FIREBASE REALTIME DATABASE ====================
# Ganti dengan URL Realtime Database milikmu (TANPA garis miring "/" di akhir)
FIREBASE_DB_URL = os.getenv(
    "FIREBASE_DB_URL",
    "https://lelesmart-iot-default-rtdb.asia-southeast1.firebasedatabase.app",
).rstrip("/")

last_logged_hour_key: Optional[str] = None  # Contoh: "2026-11-30_11"


def now_dt() -> datetime:
    return datetime.now(WIB)


def now_wib() -> str:
    return now_dt().strftime("%H:%M:%S WIB")


def firebase_put(path: str, data: dict):
    """Menyimpan/menimpa data pada node spesifik di Firebase RTDB."""
    if not FIREBASE_DB_URL or "lelesmart-iot-default-rtdb" in FIREBASE_DB_URL and os.getenv("FIREBASE_DB_URL") is None and FIREBASE_DB_URL.endswith("firebasedatabase.app") is False:
        return
    try:
        url = f"{FIREBASE_DB_URL}/{path}.json"
        res = requests.put(url, json=data, timeout=6)
        if res.status_code != 200:
            print(f"[FIREBASE PUT WARN] {path} -> HTTP {res.status_code}: {res.text}")
    except Exception as e:
        print(f"[FIREBASE PUT ERROR] {path}: {e}")


def firebase_post(path: str, data: dict):
    """Menambahkan entry baru dengan auto-generated key ke Firebase RTDB."""
    try:
        url = f"{FIREBASE_DB_URL}/{path}.json"
        res = requests.post(url, json=data, timeout=6)
        if res.status_code != 200:
            print(f"[FIREBASE POST WARN] {path} -> HTTP {res.status_code}: {res.text}")
    except Exception as e:
        print(f"[FIREBASE POST ERROR] {path}: {e}")


def firebase_get(path: str, limit_last: int = 24):
    """Mengambil N riwayat terakhir berdasarkan key dari Firebase RTDB."""
    try:
        url = f'{FIREBASE_DB_URL}/{path}.json?orderBy="$key"&limitToLast={limit_last}'
        res = requests.get(url, timeout=6)
        if res.status_code == 200 and res.json():
            return res.json()
    except Exception as e:
        print(f"[FIREBASE GET ERROR] {path}: {e}")
    return {}


# ==================== STATE GLOBAL KOLAM & AKTUATOR (ESP32-S3) ====================
kolam_state = {
    "suhu": 27.5,
    "cahaya_lux": 78000.0,
    "amonia_ppm": 1.80,
    "heater": "OFF",
    "paranet": "TUTUP",
    "decision_c45": "Menunggu data pertama dari ESP32-S3...",
    "updated_at": "Menunggu sensor...",
}

s3_command_queue: list[str] = []

pakan_config = {
    "enabled": True,
    "mode": "FIXED",       # FIXED | INTERVAL
    "fixed_hour": 8,
    "fixed_minute": 0,
    "interval_hours": 4,
}


# ==================== STATE KAMERA (ESP32-CAM) ====================
cam_state = {
    "pending_capture": False,
    "status": "IDLE",      # IDLE | CAPTURE | OK:<filename> | ERROR:<msg>
    "updated_at": "-",
}


# ==================== STATE WORKER YOLO GEODESIK (COLAB & FLUTTER) ====================
yolo_state = {
    "job_id": 0,
    "status": "IDLE",          # IDLE | PENDING | PROCESSING | DONE | ERROR
    "source": "ESP32_CAM",     # ESP32_CAM | GALLERY
    "input_image_base64": "",  # Terisi jika user upload dari Galeri HP
    "image_base64": "",        # Gambar hasil anotasi YOLO + kurva geodesik dari Colab
    "count": 0,
    "avg_length_cm": 0.0,
    "avg_area_cm2": 0.0,
    "grade": "Belum tersedia",
    "updated_at": "Sampel Lab",
}


# ==================== MODEL PYDANTIC ====================
class SensorPayload(BaseModel):
    suhu: Optional[float] = None
    cahaya_lux: Optional[float] = None
    amonia_ppm: Optional[float] = None
    heater: Optional[str] = None
    paranet: Optional[str] = None
    decision_c45: Optional[str] = None


class PakanConfigPayload(BaseModel):
    enabled: bool = True
    mode: str = "FIXED"
    fixed_hour: int = 8
    fixed_minute: int = 0
    interval_hours: int = 4


class YoloUploadPayload(BaseModel):
    image_base64: str


class YoloResultPayload(BaseModel):
    job_id: int
    status: str = "DONE"
    image_base64: str = ""
    count: int = 0
    avg_length_cm: float = 0.0
    avg_area_cm2: float = 0.0
    grade: str = "Terdeteksi"


# ==================== ROOT & HEALTH CHECK ====================
@app.get("/")
def root():
    return {
        "service": "LELESmart Backend + Firebase Online",
        "time_wib": now_wib(),
        "firebase_url": FIREBASE_DB_URL,
        "last_logged_hour": last_logged_hour_key,
        "kolam": kolam_state,
        "cam_status": cam_state["status"],
        "yolo_job": {"job_id": yolo_state["job_id"], "status": yolo_state["status"]},
    }


# ==================== ENDPOINT ESP32-S3 & DASHBOARD FLUTTER ====================
@app.get("/status-kolam")
def get_status_kolam():
    return kolam_state


@app.post("/sensor")
async def update_sensor_s3(request: Request, background_tasks: BackgroundTasks):
    """Menerima telemetri dari ESP32-S3, evaluasi C4.5, dan simpan log ke Firebase tiap pergantian jam."""
    global last_logged_hour_key

    try:
        data = await request.json()
    except Exception:
        form = await request.form()
        data = dict(form)

    if "suhu" in data and data["suhu"] is not None:
        kolam_state["suhu"] = round(float(data["suhu"]), 2)
    if "cahaya_lux" in data and data["cahaya_lux"] is not None:
        kolam_state["cahaya_lux"] = round(float(data["cahaya_lux"]), 1)
    if "amonia_ppm" in data and data["amonia_ppm"] is not None:
        kolam_state["amonia_ppm"] = round(float(data["amonia_ppm"]), 2)
    if "heater" in data and data["heater"] is not None:
        kolam_state["heater"] = str(data["heater"]).upper()
    if "paranet" in data and data["paranet"] is not None:
        kolam_state["paranet"] = str(data["paranet"]).upper()

    # Evaluasi ringkasan keputusan C4.5 untuk ditampilkan di Flutter & Firebase
    if "decision_c45" in data and data["decision_c45"]:
        kolam_state["decision_c45"] = str(data["decision_c45"])
    else:
        suhu = kolam_state["suhu"]
        lux = kolam_state["cahaya_lux"]
        amonia = kolam_state["amonia_ppm"]
        catatan = [
            "Suhu rendah -> Heater ON" if suhu < 27.0 else "Suhu ideal",
            "Cahaya terik -> Paranet TUTUP" if lux > 48000 else "Cahaya teduh -> Paranet BUKA",
            "PERINGATAN Amonia Tinggi!" if amonia >= 5.0 else "Amonia aman",
        ]
        kolam_state["decision_c45"] = " | ".join(catatan)

    dt = now_dt()
    kolam_state["updated_at"] = dt.strftime("%H:%M:%S WIB")

    # Auto-log ke Firebase RTDB setiap pergantian jam (format key: YYYY-MM-DD_HH)
    hour_key = dt.strftime("%Y-%m-%d_%H")
    if hour_key != last_logged_hour_key:
        last_logged_hour_key = hour_key
        snapshot = {
            "tanggal": dt.strftime("%Y-%m-%d"),
            "jam": dt.strftime("%H:00"),
            "timestamp": dt.strftime("%Y-%m-%d %H:%M:%S"),
            "suhu": kolam_state["suhu"],
            "cahaya_lux": kolam_state["cahaya_lux"],
            "amonia_ppm": kolam_state["amonia_ppm"],
            "heater": kolam_state["heater"],
            "paranet": kolam_state["paranet"],
            "decision_c45": kolam_state["decision_c45"],
        }
        background_tasks.add_task(firebase_put, f"riwayat_kolam/{hour_key}", snapshot)

    return {"ok": True, "kolam": kolam_state}


@app.post("/force-log-firebase")
def force_log_firebase(background_tasks: BackgroundTasks):
    """Endpoint khusus demo/presentasi untuk langsung mencatat snapshot sensor saat ini ke Firebase."""
    dt = now_dt()
    hour_key = dt.strftime("%Y-%m-%d_%H")
    snapshot = {
        "tanggal": dt.strftime("%Y-%m-%d"),
        "jam": dt.strftime("%H:%M"),
        "timestamp": dt.strftime("%Y-%m-%d %H:%M:%S"),
        "suhu": kolam_state["suhu"],
        "cahaya_lux": kolam_state["cahaya_lux"],
        "amonia_ppm": kolam_state["amonia_ppm"],
        "heater": kolam_state["heater"],
        "paranet": kolam_state["paranet"],
        "decision_c45": kolam_state["decision_c45"],
    }
    background_tasks.add_task(firebase_put, f"riwayat_kolam/{hour_key}", snapshot)
    return {"ok": True, "saved_key": hour_key, "data": snapshot}


@app.post("/paranet", response_class=PlainTextResponse)
async def report_paranet_s3(request: Request):
    """Dipanggil ESP32-S3 saat paranet selesai bergerak (BUKA/TUTUP)."""
    raw = (await request.body()).decode("utf-8").strip().upper()
    if "TUTUP" in raw:
        kolam_state["paranet"] = "TUTUP"
    elif "BUKA" in raw:
        kolam_state["paranet"] = "BUKA"
    kolam_state["updated_at"] = now_wib()
    return f"PARANET_{kolam_state['paranet']}"


@app.post("/s3-command", response_class=PlainTextResponse)
async def enqueue_s3_command(request: Request, background_tasks: BackgroundTasks):
    """Menerima perintah dari Flutter (BUKA, TUTUP, STOP, AUTO, PAKAN_MANUAL)."""
    cmd = (await request.body()).decode("utf-8").strip().upper()
    if not cmd:
        return "EMPTY_CMD"

    s3_command_queue.append(cmd)

    if cmd == "BUKA":
        kolam_state["paranet"] = "BUKA"
    elif cmd == "TUTUP":
        kolam_state["paranet"] = "TUTUP"
    elif cmd == "PAKAN_MANUAL":
        dt = now_dt()
        background_tasks.add_task(
            firebase_post,
            "riwayat_pakan",
            {
                "jenis": "MANUAL_HP",
                "waktu": dt.strftime("%Y-%m-%d %H:%M:%S"),
            },
        )

    return f"QUEUED:{cmd}"


@app.get("/s3-check", response_class=PlainTextResponse)
def poll_s3_command():
    """Di-polling oleh ESP32-S3 untuk mengambil perintah kontrol dari HP."""
    if s3_command_queue:
        return s3_command_queue.pop(0)
    return "NONE"


@app.get("/pakan-config")
def get_pakan_config():
    return pakan_config


@app.post("/pakan-config")
def set_pakan_config(cfg: PakanConfigPayload):
    pakan_config.update(cfg.model_dump())
    return {"ok": True, "config": pakan_config}


# ==================== ENDPOINT RIWAYAT FIREBASE UNTUK FLUTTER ====================
@app.get("/history-kolam")
def get_history_kolam(limit: int = 24):
    """Mengambil riwayat sensor kolam per jam dari Firebase RTDB."""
    raw = firebase_get("riwayat_kolam", limit_last=limit)
    items = []
    if isinstance(raw, dict):
        for key in sorted(raw.keys(), reverse=True):
            entry = raw[key]
            if isinstance(entry, dict):
                entry["id"] = key
                items.append(entry)
    return {"count": len(items), "items": items}


@app.get("/history-yolo")
def get_history_yolo(limit: int = 10):
    """Mengambil riwayat pengukuran panjang & grade lele dari Firebase RTDB."""
    raw = firebase_get("riwayat_scan_yolo", limit_last=limit)
    items = []
    if isinstance(raw, dict):
        for key in sorted(raw.keys(), reverse=True):
            entry = raw[key]
            if isinstance(entry, dict):
                entry["id"] = key
                items.append(entry)
    return {"count": len(items), "items": items}


# ==================== ENDPOINT KAMERA (ESP32-CAM) ====================
@app.post("/trigger", response_class=PlainTextResponse)
def trigger_camera():
    """Dipanggil Flutter / Colab untuk memerintahkan ESP32-CAM mengambil foto."""
    cam_state["pending_capture"] = True
    cam_state["status"] = "CAPTURE"
    cam_state["updated_at"] = now_wib()
    return "TRIGGERED"


@app.get("/check", response_class=PlainTextResponse)
def check_camera_command():
    """Di-polling oleh ESP32-CAM setiap beberapa detik."""
    if cam_state["pending_capture"]:
        cam_state["pending_capture"] = False
        return "CAPTURE"
    return "WAIT"


@app.get("/status", response_class=PlainTextResponse)
def get_camera_status():
    """Dibaca oleh Worker Colab untuk mengetahui apakah ESP32-CAM sudah selesai upload."""
    return cam_state["status"]


@app.post("/cam-status", response_class=PlainTextResponse)
async def update_camera_status(request: Request):
    """Dipanggil ESP32-CAM setelah upload ke Google Drive selesai (misal: OK:lele_01.jpg)."""
    raw = (await request.body()).decode("utf-8").strip()
    if raw:
        cam_state["status"] = raw
        cam_state["updated_at"] = now_wib()
    return "ACK"


# ==================== ENDPOINT WORKER YOLO GEODESIK ====================
@app.post("/yolo-start")
def start_yolo_camera_job():
    """Dipanggil Flutter saat user menekan tombol Kamera ESP32."""
    yolo_state["job_id"] += 1
    yolo_state["status"] = "PENDING"
    yolo_state["source"] = "ESP32_CAM"
    yolo_state["input_image_base64"] = ""
    yolo_state["updated_at"] = now_wib()
    return {"job_id": yolo_state["job_id"], "status": yolo_state["status"]}


@app.post("/yolo-upload")
def start_yolo_gallery_job(payload: YoloUploadPayload):
    """Dipanggil Flutter saat user memilih foto dari Galeri HP."""
    yolo_state["job_id"] += 1
    yolo_state["status"] = "PENDING"
    yolo_state["source"] = "GALLERY"
    yolo_state["input_image_base64"] = payload.image_base64
    yolo_state["updated_at"] = now_wib()
    return {"job_id": yolo_state["job_id"], "status": yolo_state["status"]}


@app.get("/yolo-job")
def get_yolo_job_for_worker():
    """Di-polling oleh Worker Google Colab untuk mengambil antrean pemrosesan."""
    return {
        "job_id": yolo_state["job_id"],
        "status": yolo_state["status"],
        "source": yolo_state["source"],
        "input_image_base64": yolo_state["input_image_base64"]
        if yolo_state["status"] == "PENDING"
        else "",
    }


@app.post("/yolo-result")
def submit_yolo_result(payload: YoloResultPayload, background_tasks: BackgroundTasks):
    """Dipanggil Worker Google Colab setelah inferensi YOLO + pengukuran geodesik selesai."""
    dt = now_dt()
    yolo_state["job_id"] = payload.job_id
    yolo_state["status"] = payload.status
    yolo_state["image_base64"] = payload.image_base64
    yolo_state["count"] = payload.count
    yolo_state["avg_length_cm"] = payload.avg_length_cm
    yolo_state["avg_area_cm2"] = payload.avg_area_cm2
    yolo_state["grade"] = payload.grade
    yolo_state["input_image_base64"] = ""  # Bersihkan memori input setelah selesai
    yolo_state["updated_at"] = dt.strftime("%H:%M:%S WIB")

    # Simpan ringkasan scan YOLO ke Firebase RTDB (tanpa base64 agar database tetap ringan)
    if payload.status == "DONE":
        background_tasks.add_task(
            firebase_post,
            "riwayat_scan_yolo",
            {
                "waktu": dt.strftime("%Y-%m-%d %H:%M:%S"),
                "source": yolo_state["source"],
                "count": payload.count,
                "avg_length_cm": payload.avg_length_cm,
                "avg_area_cm2": payload.avg_area_cm2,
                "grade": payload.grade,
            },
        )

    return {"ok": True, "job_id": yolo_state["job_id"]}


@app.get("/yolo-latest")
def get_latest_yolo_result():
    """Di-polling oleh Flutter untuk menampilkan foto anotasi & metrik panjang lele."""
    return {
        "job_id": yolo_state["job_id"],
        "status": yolo_state["status"],
        "source": yolo_state["source"],
        "image_base64": yolo_state["image_base64"],
        "count": yolo_state["count"],
        "avg_length_cm": yolo_state["avg_length_cm"],
        "avg_area_cm2": yolo_state["avg_area_cm2"],
        "grade": yolo_state["grade"],
        "updated_at": yolo_state["updated_at"],
    }
