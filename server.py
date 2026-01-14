import socket
import threading
import hashlib
import os
from datetime import datetime
import time

from config import TCP_HOST, TCP_PORT
from protocol import send_msg, recv_msg

# ---- DB connection (PostgreSQL) ----
from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD
import db_pg as DB

con = DB.connect_pg(DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD)

# ---- Auth helpers (PBKDF2) ----
def hash_password(password: str, salt: bytes = None) -> str:
    if salt is None:
        salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120_000)
    return salt.hex() + ":" + dk.hex()

def verify_password(password: str, stored: str) -> bool:
    salt_hex, dk_hex = stored.split(":")
    salt = bytes.fromhex(salt_hex)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120_000)
    return dk.hex() == dk_hex

# ---- UDP notification system ----
udp_clients = {}
udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

def udp_notify(user_id: int, payload: dict):
    addr = udp_clients.get(user_id)
    if not addr:
        return
    try:
        udp_sock.sendto(str(payload).encode("utf-8"), addr)
    except Exception:
        pass

# ---- Helpers DB ----
def require_child_owner(user_id: int, child_id: int) -> bool:
    cur = DB.cursor(con)
    cur.execute("SELECT id FROM children WHERE id=%s AND user_id=%s", (child_id, user_id))
    ok = cur.fetchone() is not None
    cur.close()
    return ok

# ---- Auto credit loop ----
def auto_credit_loop():
    while True:
        try:
            cur = DB.cursor(con)
            cur.execute("SELECT * FROM children")
            rows = cur.fetchall()
            cur.close()

            now = datetime.utcnow()

            for ch in rows:
                next_at = ch["next_credit_at"]
                if now >= next_at:
                    new_bal = ch["balance_cents"] + ch["pocket_cents"]

                    cur2 = DB.cursor(con)
                    cur2.execute(
                        "UPDATE children SET balance_cents=%s, next_credit_at=%s WHERE id=%s",
                        (new_bal, DB.add_days(ch["frequency"], now), ch["id"])
                    )
                    cur2.execute(
                        """
                        INSERT INTO transactions(child_id, amount_cents, method, label, created_at)
                        VALUES(%s,%s,%s,%s,%s)
                        """,
                        (ch["id"], ch["pocket_cents"], "auto", "AUTO", DB.now_dt())
                    )
                    con.commit()
                    cur2.close()

                    udp_notify(ch["user_id"], {
                        "type": "AUTO_CREDIT",
                        "child_id": ch["id"],
                        "amount_eur": DB.euros(ch["pocket_cents"]),
                        "new_balance_eur": DB.euros(new_bal)
                    })
        except Exception:
            pass

        time.sleep(2)

# ---- TCP handler ----
def handle_client(conn, addr):
    user_id = None
    try:
        while True:
            req = recv_msg(conn)
            action = req.get("action")

            # ---- REGISTER ----
            if action == "REGISTER":
                cur = DB.cursor(con)
                try:
                    cur.execute(
                        "INSERT INTO users(username, pass_hash, created_at) VALUES(%s,%s,%s)",
                        (req["username"], hash_password(req["password"]), DB.now_dt())
                    )
                    con.commit()
                    send_msg(conn, {"ok": True})
                except Exception:
                    con.rollback()
                    send_msg(conn, {"ok": False, "error": "USERNAME_TAKEN"})
                finally:
                    cur.close()

            # ---- LOGIN ----
            elif action == "LOGIN":
                cur = DB.cursor(con)
                cur.execute("SELECT * FROM users WHERE username=%s", (req["username"],))
                row = cur.fetchone()
                cur.close()

                if not row or not verify_password(req["password"], row["pass_hash"]):
                    send_msg(conn, {"ok": False, "error": "BAD_CREDENTIALS"})
                    continue

                user_id = row["id"]
                udp_clients[user_id] = (addr[0], int(req["udp_port"]))
                send_msg(conn, {"ok": True, "user_id": user_id})

            # ---- AUTH REQUIRED ----
            else:
                if not user_id:
                    send_msg(conn, {"ok": False, "error": "NOT_AUTH"})
                    continue

                # ---- LIST CHILDREN ----
                if action == "LIST_CHILDREN":
                    cur = DB.cursor(con)
                    cur.execute("SELECT id, first_name, balance_cents FROM children WHERE user_id=%s", (user_id,))
                    rows = cur.fetchall()
                    cur.close()

                    send_msg(conn, {"ok": True, "children": [
                        {"id": r["id"], "first_name": r["first_name"], "balance_eur": DB.euros(r["balance_cents"])}
                        for r in rows
                    ]})

                # ---- CREATE CHILD ----
                elif action == "CREATE_CHILD":
                    now = datetime.utcnow()
                    cur = DB.cursor(con)
                    cur.execute(
                        """
                        INSERT INTO children(user_id, first_name, balance_cents, pocket_cents, frequency, paypal, iban, next_credit_at)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                        """,
                        (
                            user_id,
                            req["first_name"],
                            DB.cents(float(req["start_eur"])),
                            DB.cents(float(req["pocket_eur"])),
                            req["frequency"],
                            req.get("paypal"),
                            req.get("iban"),
                            DB.add_days(req["frequency"], now)
                        )
                    )
                    con.commit()
                    cur.close()
                    send_msg(conn, {"ok": True})

                # ---- GET CHILD ----
                elif action == "GET_CHILD":
                    child_id = int(req["child_id"])
                    if not require_child_owner(user_id, child_id):
                        send_msg(conn, {"ok": False, "error": "FORBIDDEN"})
                        continue

                    cur = DB.cursor(con)
                    cur.execute("SELECT * FROM children WHERE id=%s", (child_id,))
                    ch = cur.fetchone()
                    cur.close()

                    send_msg(conn, {"ok": True, "child": {
                        "id": ch["id"],
                        "first_name": ch["first_name"],
                        "balance_eur": DB.euros(ch["balance_cents"]),
                        "pocket_eur": DB.euros(ch["pocket_cents"]),
                        "frequency": ch["frequency"],
                        "paypal": ch["paypal"],
                        "iban": ch["iban"]
                    }})

                # ---- EDIT CHILD ----
                elif action == "EDIT_CHILD":
                    child_id = int(req["child_id"])
                    if not require_child_owner(user_id, child_id):
                        send_msg(conn, {"ok": False, "error": "FORBIDDEN"})
                        continue

                    cur = DB.cursor(con)
                    cur.execute(
                        """
                        UPDATE children
                        SET first_name=%s, pocket_cents=%s, frequency=%s, paypal=%s, iban=%s
                        WHERE id=%s AND user_id=%s
                        """,
                        (
                            req["first_name"],
                            DB.cents(float(req["pocket_eur"])),
                            req["frequency"],
                            req.get("paypal"),
                            req.get("iban"),
                            child_id, user_id
                        )
                    )
                    con.commit()
                    cur.close()
                    send_msg(conn, {"ok": True})

                # ---- ADD MONEY (CORRIGÉ) ----
                elif action == "ADD_MONEY":
                    child_id = int(req["child_id"])
                    amount_eur = float(req["amount_eur"])
                    method = req.get("method", "cash")

                    if method not in ("cash", "paypal", "bank"):
                        method = "cash"

                    if amount_eur <= 0 or not require_child_owner(user_id, child_id):
                        send_msg(conn, {"ok": False, "error": "BAD_REQUEST"})
                        continue

                    cur = DB.cursor(con)
                    cur.execute("SELECT balance_cents FROM children WHERE id=%s", (child_id,))
                    bal = cur.fetchone()["balance_cents"]
                    new_bal = bal + DB.cents(amount_eur)

                    cur.execute("UPDATE children SET balance_cents=%s WHERE id=%s", (new_bal, child_id))
                    cur.execute(
                        """
                        INSERT INTO transactions(child_id, amount_cents, method, label, created_at)
                        VALUES(%s,%s,%s,%s,%s)
                        """,
                        (child_id, DB.cents(amount_eur), method, "AJOUT", DB.now_dt())
                    )
                    con.commit()
                    cur.close()

                    udp_notify(user_id, {"type": "BALANCE_UPDATE", "child_id": child_id, "balance_eur": DB.euros(new_bal)})
                    send_msg(conn, {"ok": True, "balance_eur": DB.euros(new_bal)})
                # ---- DELETE CHILD ----
                elif action == "DELETE_CHILD":
                    child_id = int(req["child_id"])

                    if not require_child_owner(user_id, child_id):
                        send_msg(conn, {"ok": False, "error": "FORBIDDEN"})
                        continue

                    cur = DB.cursor(con)
                    # Supprimer l'historique puis l'enfant
                    cur.execute("DELETE FROM transactions WHERE child_id=%s", (child_id,))
                    cur.execute("DELETE FROM children WHERE id=%s AND user_id=%s", (child_id, user_id))
                    con.commit()
                    cur.close()

                    send_msg(conn, {"ok": True})

                # ---- WITHDRAW ----
                elif action == "WITHDRAW":
                    child_id = int(req["child_id"])
                    amount_eur = float(req["amount_eur"])
                    method = req["method"]

                    if amount_eur <= 0 or not require_child_owner(user_id, child_id):
                        send_msg(conn, {"ok": False, "error": "BAD_REQUEST"})
                        continue

                    cur = DB.cursor(con)
                    cur.execute("SELECT * FROM children WHERE id=%s", (child_id,))
                    ch = cur.fetchone()

                    amount_c = DB.cents(amount_eur)
                    if ch["balance_cents"] < amount_c:
                        send_msg(conn, {"ok": False, "error": "NOT_ENOUGH"})
                        cur.close()
                        continue

                    if method == "paypal" and not ch["paypal"]:
                        send_msg(conn, {"ok": False, "error": "NO_PAYPAL"})
                        cur.close()
                        continue
                    if method == "bank" and not ch["iban"]:
                        send_msg(conn, {"ok": False, "error": "NO_IBAN"})
                        cur.close()
                        continue

                    new_bal = ch["balance_cents"] - amount_c
                    cur.execute("UPDATE children SET balance_cents=%s WHERE id=%s", (new_bal, child_id))
                    cur.execute(
                        """
                        INSERT INTO transactions(child_id, amount_cents, method, label, created_at)
                        VALUES(%s,%s,%s,%s,%s)
                        """,
                        (child_id, -amount_c, method, "RETRAIT", DB.now_dt())
                    )
                    con.commit()
                    cur.close()

                    udp_notify(user_id, {"type": "BALANCE_UPDATE", "child_id": child_id, "balance_eur": DB.euros(new_bal)})
                    send_msg(conn, {"ok": True, "balance_eur": DB.euros(new_bal)})

                # ---- HISTORY ----
                elif action == "HISTORY":
                    child_id = int(req["child_id"])
                    if not require_child_owner(user_id, child_id):
                        send_msg(conn, {"ok": False, "error": "FORBIDDEN"})
                        continue

                    cur = DB.cursor(con)
                    cur.execute(
                        """
                        SELECT amount_cents, method, label, created_at
                        FROM transactions
                        WHERE child_id=%s
                        ORDER BY id DESC
                        LIMIT 200
                        """,
                        (child_id,)
                    )
                    rows = cur.fetchall()
                    cur.close()

                    send_msg(conn, {"ok": True, "history": [
                        {
                            "amount_eur": DB.euros(r["amount_cents"]),
                            "method": r["method"],
                            "label": r["label"],
                            "created_at": str(r["created_at"])
                        } for r in rows
                    ]})

                else:
                    send_msg(conn, {"ok": False, "error": "UNKNOWN_ACTION"})

    except Exception:
        pass
    finally:
        conn.close()

def main():
    threading.Thread(target=auto_credit_loop, daemon=True).start()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((TCP_HOST, TCP_PORT))
    srv.listen(50)
    print(f"[SERVER] TCP listening on {TCP_HOST}:{TCP_PORT}")

    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()

if __name__ == "__main__":
    main()
