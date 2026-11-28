from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse

app = FastAPI()

state = {
    "capture_pending": False,
    "paranet_status": "BUKA",
    "last_cam_status": "IDLE"
}

@app.get("/")
def home():
    return {"status": "LELESmart Bridge Online", "state": state}

# Dipanggil oleh Flutter saat tombol Jepret dipencet
@app.post("/trigger", response_class=PlainTextResponse)
def trigger_capture():
    state["capture_pending"] = True
    state["last_cam_status"] = "WAITING_CAM"
    return "OK_TRIGGERED"

# Dipanggil Flutter / ESP32-S3 untuk update status paranet
@app.post("/paranet", response_class=PlainTextResponse)
async def set_paranet(request: Request):
    body = (await request.body()).decode().strip().upper()
    if "TUTUP" in body or body == "1":
        state["paranet_status"] = "TUTUP"
    else:
        state["paranet_status"] = "BUKA"
    return f"PARANET_{state['paranet_status']}"

# Dipanggil ESP32-CAM tiap 3 detik untuk cek perintah
@app.get("/check", response_class=PlainTextResponse)
def check_command():
    paranet_msg = f"PARANET_{state['paranet_status']}"
    if state["capture_pending"]:
        state["capture_pending"] = False
        return f"CAPTURE|{paranet_msg}"
    return f"IDLE|{paranet_msg}"

# Dipanggil ESP32-CAM untuk lapor hasil upload ke Google Drive
@app.post("/cam-status", response_class=PlainTextResponse)
async def update_cam_status(request: Request):
    status_text = (await request.body()).decode().strip()
    state["last_cam_status"] = status_text
    return "RECEIVED"

# Dipanggil Flutter untuk cek apakah foto sudah masuk Drive
@app.get("/status", response_class=PlainTextResponse)
def get_cam_status():
    return state["last_cam_status"]
