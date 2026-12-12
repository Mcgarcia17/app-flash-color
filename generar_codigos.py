import json
import os
import secrets
import string

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CODES_FILE = os.path.join(BASE_DIR, "codes.json")


def load_codes():
    if not os.path.exists(CODES_FILE):
        return {}
    with open(CODES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_codes(codes):
    with open(CODES_FILE, "w", encoding="utf-8") as f:
        json.dump(codes, f, indent=2, ensure_ascii=False)


def random_code(prefix, length=6):
    alphabet = string.ascii_uppercase + string.digits
    token = "".join(secrets.choice(alphabet) for _ in range(length))
    return f"{prefix}-{token}"


def generate_codes(count=3, scope="single", hex_color=None):
    codes = load_codes()
    prefix = "PACK" if scope == "pack" else "COLOR"
    created = []

    clean_hex = hex_color.strip().lower() if isinstance(hex_color, str) and hex_color.strip() else None

    while len(created) < count:
        new_code = random_code(prefix)
        if new_code not in codes:
            codes[new_code] = {
                "scope": scope,
                "used": False,
                "hex": None if scope == "pack" else clean_hex
            }
            created.append(new_code)

    save_codes(codes)
    return created


if __name__ == "__main__":
    # Códigos para cualquier color individual (hex: null -> toma el color que toque el usuario)
    nuevos_color = generate_codes(count=5, scope="single")
    # Códigos para desbloquear todo el Pack PRO
    nuevos_pack = generate_codes(count=2, scope="pack")

    print("Códigos COLOR (cualquier color):", nuevos_color)
    print("Códigos PACK (todo PRO):", nuevos_pack)