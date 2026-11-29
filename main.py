from datetime import datetime, timezone, timedelta
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

WIB = timezone(timedelta(hours=7))

state = {
    "capture_pending": False,
    "paranet_status": "BUKA",
    "last_cam_status": "IDLE",
    "s3_command": "NONE",
}

pakan_config = {
    "enabled": True,
    "mode": "FIXED",        # "FIXED" (Jam Tetap) atau "INTERVAL" (Tiap 4j)
    "fixed_hour": 8,
    "fixed_minute": 0,
    "interval_hours": 4,
}

sensor_data = {
    "suhu": 28.0,
    "cahaya_lux": 0.0,
    "amonia_ppm": 0.5,
    "heater": "OFF",
    "paranet": "BUKA",
    "status_amonia": "AMAN",
    "decision_c45": "Suhu_Normal (Heater_OFF) | Amonia_Rendah | Paranet_OFF",
    "updated_at": None,
}

class SensorPayload(BaseModel):
    suhu: float
    cahaya_lux: float
    amonia_ppm: float
    heater: str
    paranet: str
    status_amonia: str
    decision_c45: str

class PakanConfigPayload(BaseModel):
    enabled: bool
    mode: str
    fixed_hour: int
    fixed_minute: int
    interval_hours: int = 4

@app.get("/")
def home():
    return {
        "status": "LELESmart Bridge Online",
        "state": state,
        "pakan_config": pakan_config,
        "sensor": sensor_data,
    }

# ===================== ENDPOINT ESP32-CAM & FLUTTER =====================

@app.post("/trigger", response_class=PlainTextResponse)
def trigger_capture():
    state["capture_pending"] = True
    state["last_cam_status"] = "WAITING_CAM"
    return "OK_TRIGGERED"

@app.post("/paranet", response_class=PlainTextResponse)
async def set_paranet(request: Request):
    body = (await request.body()).decode().strip().upper()
    if "TUTUP" in body or body == "1":
        state["paranet_status"] = "TUTUP"
    else:
        state["paranet_status"] = "BUKA"
    sensor_data["paranet"] = state["paranet_status"]
    return f"PARANET_{state['paranet_status']}"

@app.get("/check", response_class=PlainTextResponse)
def check_command():
    paranet_msg = f"PARANET_{state['paranet_status']}"
    if state["capture_pending"]:
        state["capture_pending"] = False
        return f"CAPTURE|{paranet_msg}"
    return f"IDLE|{paranet_msg}"

@app.post("/cam-status", response_class=PlainTextResponse)
async def update_cam_status(request: Request):
    status_text = (await request.body()).decode().strip()
    state["last_cam_status"] = status_text
    return "RECEIVED"

@app.get("/status", response_class=PlainTextResponse)
def get_cam_status():
    return state["last_cam_status"]

# ===================== ENDPOINT SENSOR REALTIME & KONTROL ESP32-S3 =====================

@app.post("/sensor")
def update_sensor_data(payload: SensorPayload):
    sensor_data.update(payload.dict())
    sensor_data["paranet"] = state["paranet_status"]
    sensor_data["updated_at"] = datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S WIB")
    return {"status": "OK", "data": sensor_data}

@app.get("/status-kolam")
def get_status_kolam():
    return {
        **sensor_data,
        "paranet": state["paranet_status"],
        "cam_status": state["last_cam_status"],
    }

@app.post("/s3-command", response_class=PlainTextResponse)
async def set_s3_command(request: Request):
    cmd = (await request.body()).decode().strip().upper()
    if cmd in ["PAKAN_MANUAL", "PAKAN", "BUKA", "TUTUP", "AUTO", "STOP"]:
        state["s3_command"] = cmd
        if cmd == "BUKA":
            state["paranet_status"] = "BUKA"
            sensor_data["paranet"] = "BUKA"
        elif cmd == "TUTUP":
            state["paranet_status"] = "TUTUP"
            sensor_data["paranet"] = "TUTUP"
        return f"QUEUED_{cmd}"
    return "INVALID_CMD"

@app.get("/s3-check", response_class=PlainTextResponse)
def check_s3_command():
    cmd = state["s3_command"]
    state["s3_command"] = "NONE"
    return cmd

# ===================== ENDPOINT JADWAL PAKAN OTOMATIS =====================

@app.post("/pakan-config")
def update_pakan_config(payload: PakanConfigPayload):
    mode_upper = payload.mode.strip().upper()
    pakan_config["enabled"] = payload.enabled
    pakan_config["mode"] = "INTERVAL" if mode_upper == "INTERVAL" else "FIXED"
    pakan_config["fixed_hour"] = max(0, min(23, payload.fixed_hour))
    pakan_config["fixed_minute"] = max(0, min(59, payload.fixed_minute))
    pakan_config["interval_hours"] = max(1, min(24, payload.interval_hours))
    return {"status": "OK", "pakan_config": pakan_config}

@app.get("/pakan-config")
def get_pakan_config():
    return pakan_config
