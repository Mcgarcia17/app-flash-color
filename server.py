import json
import os
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CODES_FILE = os.path.join(BASE_DIR, "codes.json")

app = Flask(__name__)
CORS(app)


def load_codes():
    if not os.path.exists(CODES_FILE):
        return {}
    with open(CODES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_codes(codes):
    with open(CODES_FILE, "w", encoding="utf-8") as f:
        json.dump(codes, f, indent=2, ensure_ascii=False)


@app.get("/")
@app.get("/index.html")
def serve_index():
    return send_from_directory(BASE_DIR, "index.html")


@app.post("/api/validar-codigo")
def validar_codigo():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    requested_color = str(data.get("color", "")).strip().lower()

    codes = load_codes()

    if not code or code not in codes:
        return jsonify({"valid": False, "error": "Código inválido"}), 400

    entry = codes[code]
    if entry.get("used"):
        return jsonify({"valid": False, "error": "El código ya fue canjeado"}), 400

    assigned_hex = entry.get("hex") or requested_color or None
    entry["used"] = True
    save_codes(codes)

    return jsonify({
        "valid": True,
        "scope": entry.get("scope"),
        "hex": assigned_hex
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)