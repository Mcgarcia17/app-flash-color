import base64
import json
import os
import smtplib
import traceback
from email.message import EmailMessage
from urllib import error, parse, request as urlrequest
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CODES_FILE = os.path.join(BASE_DIR, "codes.json")

app = Flask(__name__)
CORS(app)

# Respaldo en memoria para evitar reasignar códigos ya entregados si el disco efímero se reinicia
_used_codes_memory = set()


def load_codes():
    if not os.path.exists(CODES_FILE):
        return {}
    with open(CODES_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    for code in _used_codes_memory:
        if code in data and isinstance(data[code], dict):
            data[code]["used"] = True
    return data


def save_codes(codes):
    with open(CODES_FILE, "w", encoding="utf-8") as f:
        json.dump(codes, f, indent=2, ensure_ascii=False)


def find_and_reserve_code(scope=None):
    codes = load_codes()
    for code, entry in codes.items():
        if not isinstance(entry, dict):
            continue
        if entry.get("used") or code in _used_codes_memory:
            continue
        if scope and entry.get("scope") != scope:
            continue

        entry["used"] = True
        _used_codes_memory.add(code)
        try:
            save_codes(codes)
        except OSError:
            pass
        return code, entry
    return None, None


def send_activation_email(to_email, code, scope):
    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    from_email = os.environ.get("RESEND_FROM", "Flash Color <onboarding@resend.dev>").strip()

    if not api_key:
        raise RuntimeError("Falta la variable RESEND_API_KEY en el entorno")

    payload = {
        "from": from_email,
        "to": [to_email],
        "subject": "Tu código de activación - Flash Color",
        "text": (
            f"¡Gracias por tu compra!\n\n"
            f"Tu código de activación ({scope or 'estándar'}) es: {code}\n"
            f"Ingrésalo en la aplicación para activar tu acceso."
        ),
    }

    req = urlrequest.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
        method="POST",
    )

    try:
        with urlrequest.urlopen(req, timeout=20) as resp:
            if resp.status not in (200, 201, 202):
                raise RuntimeError(f"Resend devolvió estado HTTP {resp.status}")
    except error.HTTPError as e:
        body_err = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Error HTTP {e.code} de Resend: {body_err}")


def get_paypal_base_url():
    env = os.environ.get("PAYPAL_ENV", "live").strip().lower()
    if env == "sandbox":
        return "https://api-m.sandbox.paypal.com"
    return "https://api-m.paypal.com"


def verify_paypal_webhook_signature(raw_body, headers):
    client_id = os.environ.get("PAYPAL_CLIENT_ID", "").strip()
    secret = os.environ.get("PAYPAL_SECRET", "").strip()
    webhook_id = os.environ.get("PAYPAL_WEBHOOK_ID", "").strip()

    if not all([client_id, secret, webhook_id]):
        return False, "Faltan PAYPAL_CLIENT_ID, PAYPAL_SECRET o PAYPAL_WEBHOOK_ID"

    base_url = get_paypal_base_url()

    # 1. Obtener token OAuth2
    token_data = parse.urlencode({"grant_type": "client_credentials"}).encode("utf-8")
    basic_auth = base64.b64encode(f"{client_id}:{secret}".encode("utf-8")).decode("ascii")

    token_req = urlrequest.Request(
        f"{base_url}/v1/oauth2/token",
        data=token_data,
        headers={
            "Authorization": f"Basic {basic_auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )

    try:
        with urlrequest.urlopen(token_req, timeout=15) as resp:
            token_json = json.loads(resp.read().decode("utf-8"))
            access_token = token_json.get("access_token")
    except error.HTTPError as e:
        return False, f"Error obteniendo token PayPal: HTTP {e.code}"
    except Exception as e:
        return False, f"Error de red al obtener token PayPal: {e}"

    if not access_token:
        return False, "No se recibió access_token de PayPal"

    # 2. Verificar firma del webhook
    try:
        webhook_event = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return False, "Cuerpo JSON inválido"

    verify_payload = {
        "auth_algo": headers.get("PAYPAL-AUTH-ALGO", ""),
        "cert_url": headers.get("PAYPAL-CERT-URL", ""),
        "transmission_id": headers.get("PAYPAL-TRANSMISSION-ID", ""),
        "transmission_sig": headers.get("PAYPAL-TRANSMISSION-SIG", ""),
        "transmission_time": headers.get("PAYPAL-TRANSMISSION-TIME", ""),
        "webhook_id": webhook_id,
        "webhook_event": webhook_event,
    }

    verify_req = urlrequest.Request(
        f"{base_url}/v1/notifications/verify-webhook-signature",
        data=json.dumps(verify_payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urlrequest.urlopen(verify_req, timeout=15) as resp:
            verify_json = json.loads(resp.read().decode("utf-8"))
            status = verify_json.get("verification_status")
            if status == "SUCCESS":
                return True, "Firma válida"
            return False, f"Estado de verificación PayPal: {status}"
    except error.HTTPError as e:
        return False, f"Error verificando firma PayPal: HTTP {e.code}"
    except Exception as e:
        return False, f"Error de red verificando firma PayPal: {e}"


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
    if entry.get("used") or code in _used_codes_memory:
        return jsonify({"valid": False, "error": "El código ya fue canjeado"}), 400

    assigned_hex = entry.get("hex") or requested_color or None
    entry["used"] = True
    _used_codes_memory.add(code)
    try:
        save_codes(codes)
    except OSError:
        pass

    return jsonify({
        "valid": True,
        "scope": entry.get("scope"),
        "hex": assigned_hex
    })


@app.post("/api/paypal-webhook")
def paypal_webhook():
    # Por defecto desactivado en pruebas con PowerShell para no bloquear simulaciones.
    # Actívalo en Render poniendo VERIFY_PAYPAL_SIGNATURE=true cuando recibas webhooks reales.
    verify_sig = os.environ.get("VERIFY_PAYPAL_SIGNATURE", "false").strip().lower() == "true"

    if verify_sig:
        ok_sig, sig_msg = verify_paypal_webhook_signature(request.get_data(), request.headers)
        if not ok_sig:
            return jsonify({"ok": False, "error": f"Firma inválida: {sig_msg}"}), 401

    payload = request.get_json(silent=True) or {}
    event_type = payload.get("event_type")

    if event_type != "PAYMENT.CAPTURE.COMPLETED":
        return jsonify({"status": "ignored", "event_type": event_type}), 200

    resource = payload.get("resource") or {}
    payer = resource.get("payer") or {}
    buyer_email = (payer.get("email_address") or "").strip()
    scope = (resource.get("custom_id") or "").strip().lower() or None

    if not buyer_email:
        return jsonify({"ok": False, "error": "Falta email_address en resource.payer"}), 400

    code, entry = find_and_reserve_code(scope=scope)
    if not code:
        return jsonify({"ok": False, "error": "No hay códigos disponibles en codes.json"}), 409

    try:
        send_activation_email(buyer_email, code, entry.get("scope"))
    except Exception as e:
        print(f"ERROR ENVIANDO CORREO ({type(e).__name__}): {e}", flush=True)
        print(traceback.format_exc(), flush=True)
        return jsonify({
            "ok": False,
            "error": f"Error enviando correo: {e}",
            "type": type(e).__name__
        }), 500

    return jsonify({
        "ok": True,
        "sent_to": buyer_email,
        "code": code,
        "scope": entry.get("scope")
    }), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
